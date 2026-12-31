import asyncio
import json
import logging
import math
import re
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import orjson
except ImportError:
    class _JsonFallback:
        @staticmethod
        def dumps(obj):
            return json.dumps(obj, default=str).encode()

    orjson = _JsonFallback()
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, HTTPException, Request, Response

from src.api.schemas import (
    AccountSnapshot,
    SystemHealth,
    PositionItem,
    CandlePoint,
    SignalMarker,
    LogEntry,
    BotConfigPayload,
    HealthResponse,
    BotState,
    ExecutionMode,
    LogLevel,
    SignalType,
    ModifyLevelsRequest,
    ModifyLevelsResponse,
    ImpactEstimate,
)
from src.api.provider import TelemetryProvider, MockExnessCentStream
from src.api.kpi import build_kpi_snapshot
from src.core.asset_class import calibration_table
from src.core.scanner import empty_scanner_snapshot
from src.api.auth import configured_api_token, require_api_token, token_matches
from src.brokers.paper import ReproduciblePaperBroker
from src.brokers.mt5_exness.bridge import BrokerOutcomeUnknownError

log = logging.getLogger(__name__)

router = APIRouter()

_provider: TelemetryProvider = MockExnessCentStream()
_ws_clients: set[WebSocket] = set()
_provider_started = False


def get_provider() -> TelemetryProvider:
    return _provider


_LOG_LINE_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2}) (?P<time>\d{2}:\d{2}:\d{2}),(?P<ms>\d{3}) "
    r"(?P<level>[A-Z]+) (?P<logger>[\w\.]+) (?P<message>.*)$"
)
_LOG_SOURCE_LABELS = {
    "src.risk.manager": "RiskManager",
    "src.agents.agents": "RiskGuard/Agents",
    "src.ml.model": "ML",
    "src.main": "Orchestrator",
    "src.brokers.mt5_exness.bridge": "MT5Bridge",
    "src.api.routes": "Telemetry",
    "src.api.app": "API",
    "httpx": "HTTP",
}
_LOG_TAIL_NOISE = ("stale ticks", "health: kill_switch active")
_TRADE_HINTS = (
    "position opened",
    "position closed",
    "order executed",
    "order filled",
    "order sent",
    "trade executed",
    "ticket=",
)


def _parse_bot_log_line(line: str) -> LogEntry | None:
    """Convertit une ligne du fichier bot.log en LogEntry normalisée (lecture seule)."""
    raw = line.rstrip("\r\n")
    if not raw.strip():
        return None
    match = _LOG_LINE_RE.match(raw)
    if not match:
        return None
    raw_level = match.group("level").upper()
    logger_name = match.group("logger")
    message = match.group("message").strip()
    try:
        naive = datetime.strptime(f"{match.group('date')} {match.group('time')}", "%Y-%m-%d %H:%M:%S")
        naive = naive.replace(microsecond=int(match.group("ms")) * 1000)
        ts = naive.astimezone().astimezone(timezone.utc)
    except ValueError:
        ts = datetime.now(timezone.utc)
    if raw_level in ("ERROR", "CRITICAL", "FATAL"):
        level = LogLevel.ERROR
    elif raw_level in ("WARNING", "WARN"):
        level = LogLevel.WARN
    else:
        level = LogLevel.INFO
    lower = message.lower()
    if "kill switch" in lower or "kill-switch" in lower:
        level = LogLevel.RISK
    elif any(hint in lower for hint in _TRADE_HINTS):
        level = LogLevel.TRADE
    elif logger_name == "src.risk.manager" and level == LogLevel.WARN:
        level = LogLevel.RISK
    source = _LOG_SOURCE_LABELS.get(logger_name, logger_name.rsplit(".", 1)[-1])
    return LogEntry(
        timestamp=ts,
        level=level,
        source=source,
        message=message,
        metadata={"origin": "bot.log", "logger": logger_name, "raw_level": raw_level},
    )


def _enabled_symbols(provider: TelemetryProvider) -> list[str]:
    try:
        symbols = list(provider.get_symbols())
    except Exception:
        symbols = []
    return symbols or ["EURUSDc", "XAUUSDc", "BTCUSDc"]


async def _broadcast(event: dict) -> None:
    dead = []
    payload = orjson.dumps(event).decode()
    for ws in list(_ws_clients):
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _ws_clients.discard(ws)


def _on_telemetry_event(event: dict) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.create_task(_broadcast(event))


_provider.subscribe(_on_telemetry_event)


@router.get("/api/health", response_model=HealthResponse)
@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    snapshot = _provider.get_system_health()
    bot_state = getattr(snapshot.bot_state, "value", snapshot.bot_state)
    return HealthResponse(
        ok=True,
        running=snapshot.bot_state == BotState.RUNNING,
        kill_switch=snapshot.bot_state == BotState.KILL_SWITCH_ACTIVE,
        dry_run=snapshot.execution_mode != ExecutionMode.LIVE_MT5,
        paused=snapshot.bot_state == BotState.PAUSED,
        bot_state=str(bot_state) if bot_state else None,
    )


def _is_loopback_host(value: str) -> bool:
    """Vrai si la valeur est un hote de boucle locale (127.0.0.1, localhost, ::1), avec ou sans port."""
    host = (value or "").strip().lower()
    if not host:
        return False
    if host.startswith("["):
        end = host.find("]")
        host = host[1:end] if end > 0 else host
    elif host.count(":") == 1:
        host = host.rsplit(":", 1)[0]
    return host in {"127.0.0.1", "localhost", "::1"}


@router.get("/api/local-session")
async def local_session(request: Request, response: Response) -> dict[str, str]:
    """Fournit le jeton API au dashboard local uniquement (boucle locale), pour eviter la saisie manuelle.

    Refuse si le serveur n'ecoute pas en boucle locale, si le client ou l'en-tete Host n'est pas
    loopback (protection contre le DNS rebinding), si la requete est relayee par un proxy
    (en-tetes X-Forwarded-For / Forwarded / X-Real-IP presents) ou si l'en-tete X-MSB-Client attendu
    est absent.
    """
    from src.core.config import get_settings

    settings = get_settings()
    proxied = any(
        request.headers.get(header)
        for header in ("x-forwarded-for", "forwarded", "x-real-ip", "x-forwarded-host")
    )
    client_host = request.client.host if request.client else ""
    host_header = request.headers.get("host", "")
    is_local = (
        _is_loopback_host(getattr(settings, "api_host", ""))
        and _is_loopback_host(client_host)
        and _is_loopback_host(host_header)
    )
    client_tag = request.headers.get("x-msb-client", "").strip().lower()
    if proxied or not is_local or client_tag != "dashboard":
        raise HTTPException(status_code=403, detail="Local session bootstrap is restricted to loopback dashboard clients")
    token = configured_api_token()
    if token is None:
        raise HTTPException(status_code=503, detail="API access token is not configured")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return {"token": token}


@router.get("/state", dependencies=[Depends(require_api_token)])
async def get_state_legacy() -> dict[str, Any]:
    account = _provider.get_account_snapshot()
    health = _provider.get_system_health()
    positions = _provider.get_positions()
    dual = {
        "balance": {"standard": account.balance_standard, "raw": account.balance_raw, "label": f"{account.balance_standard:.2f} {account.currency}"},
        "equity": {"standard": account.equity_standard, "raw": account.equity_raw, "label": f"{account.equity_standard:.2f} {account.currency}"},
        "margin_free": {"standard": account.margin_free_raw / account.cent_scale, "raw": account.margin_free_raw, "label": f"{(account.margin_free_raw / account.cent_scale):.2f} {account.currency}"},
        "margin_used": {"standard": account.margin_used_standard, "raw": account.margin_used_raw, "label": f"{account.margin_used_standard:.2f} {account.currency}"},
        "profit": {"standard": account.floating_pnl_standard, "raw": account.floating_pnl_raw, "label": f"{account.floating_pnl_standard:.2f} {account.currency}"},
    }
    return {
        "account": account.model_dump(mode="json"),
        "dual": dual,
        "health": health.model_dump(mode="json"),
        "positions": [p.model_dump(mode="json") for p in positions],
    }


@router.get("/api/state", dependencies=[Depends(require_api_token)])
async def get_state() -> dict[str, Any]:
    account = _provider.get_account_snapshot()
    health = _provider.get_system_health()
    positions = _provider.get_positions()
    candles = {}
    signals = {}
    timeframe = _provider.get_config().timeframe or "M5"
    for sym in _enabled_symbols(_provider):
        candles[sym] = [c.model_dump(mode="json") for c in _provider.get_candles(sym, timeframe, 200)]
        signals[sym] = [s.model_dump(mode="json") for s in _provider.get_signals(sym, 50)]
    return {
        "account": account.model_dump(mode="json"),
        "health": health.model_dump(mode="json"),
        "positions": [p.model_dump(mode="json") for p in positions],
        "candles": candles,
        "signals": signals,
        "equity_curve": list(_provider._equity_curve) if hasattr(_provider, "_equity_curve") else [],
        "scanner": _safe_scanner_snapshot(_provider, limit=300),
    }


@router.get("/api/kpi", dependencies=[Depends(require_api_token)])
async def get_kpi() -> dict[str, Any]:
    """Instantane KPI lecture seule pour le widget du lanceur (aucune ecriture, aucun ordre)."""
    return await build_kpi_snapshot(_provider)


def _safe_scanner_snapshot(provider, limit: int = 200) -> dict[str, Any]:
    try:
        snapshot = provider.get_scanner_snapshot(limit=limit)
        if isinstance(snapshot, dict):
            return snapshot
    except Exception as exc:  # pragma: no cover - degrade sans casser /api/state
        log.warning("scanner snapshot unavailable: %s", exc)
    return empty_scanner_snapshot()


@router.get("/api/scanner", dependencies=[Depends(require_api_token)])
async def get_scanner(
    limit: int = 200,
    status: str | None = None,
    symbol: str | None = None,
) -> dict[str, Any]:
    """Journal réel des décisions du scanner (exécuté / rejeté / bloqué / échoué).

    `stats` reste global à la session du bot ; `records` est filtré/paginé
    (du plus récent au plus ancien)."""
    try:
        limit = max(1, min(int(limit or 200), 600))
    except (TypeError, ValueError):
        limit = 200
    snapshot = _safe_scanner_snapshot(_provider, limit=600)
    records = list(snapshot.get("records", []) or [])
    status_filter = (status or "").strip().lower()
    if status_filter in ("executed", "rejected", "blocked", "failed"):
        records = [r for r in records if str(r.get("status")) == status_filter]
    else:
        status_filter = ""
    sym_filter = (symbol or "").strip().upper()
    if sym_filter:
        records = [r for r in records if str(r.get("symbol", "")).upper().startswith(sym_filter)]
    return {
        "records": records[:limit],
        "stats": snapshot.get("stats") or empty_scanner_snapshot()["stats"],
        "max_seq": int(snapshot.get("max_seq", 0) or 0),
        "filters": {
            "limit": limit,
            "status": status_filter or None,
            "symbol": sym_filter or None,
        },
    }


@router.get("/api/config", response_model=BotConfigPayload, dependencies=[Depends(require_api_token)])
async def get_config() -> BotConfigPayload:
    return _provider.get_config()


_RISK_ENVELOPE_FIELDS = (
    "risk_per_trade_pct",
    "max_daily_loss_pct",
    "max_drawdown_pct",
    "real_cent_max_lot",
    "max_open_positions",
    "max_positions_per_symbol",
    "max_total_lots",
    "max_strategy_lots",
    "max_margin_usage_pct",
    "max_spread_points",
    "max_spread_points_metals",
    "max_spread_points_crypto",
)


def _risk_envelope() -> dict[str, Any]:
    """Plafonds de risque lus dans le ``.env`` (jamais dans le runtime deja applique).

    L'API peut resserrer un plafond, jamais l'elargir : seule une modification du
    ``.env`` (avec redemarrage) autorise un elargissement.
    """
    from src.core.config import Settings as _Settings

    base = _Settings()
    limits = {
        name: float(getattr(base, name))
        for name in _RISK_ENVELOPE_FIELDS
        if getattr(base, name, None) is not None
    }
    return {"limits": limits, "allow_min_lot_override": bool(base.allow_min_lot_override)}


@router.post("/api/config", response_model=BotConfigPayload, dependencies=[Depends(require_api_token)])
async def set_config(config: BotConfigPayload) -> BotConfigPayload:
    current = _provider.get_config()
    protected_fields = ("allow_live_trading", "allow_real_cent_trading", "dry_run")
    changed_fields = [
        name
        for name in protected_fields
        if name in config.model_fields_set and getattr(config, name) != getattr(current, name)
    ]
    if changed_fields:
        raise HTTPException(status_code=403, detail="Les verrous de trading sont modifiables uniquement via .env")
    config = config.model_copy(update={name: getattr(current, name) for name in protected_fields})
    envelope = _risk_envelope()
    loosened = [
        f"{name}={getattr(config, name)}>{ceiling}"
        for name, ceiling in envelope["limits"].items()
        if name in config.model_fields_set
        and getattr(config, name, None) is not None
        and float(getattr(config, name)) > ceiling + 1e-9
    ]
    if config.allow_min_lot_override and not envelope["allow_min_lot_override"]:
        loosened.append("allow_min_lot_override=true")
    if loosened:
        raise HTTPException(
            status_code=403,
            detail="Élargissement de risque refusé via l'API (plafonds .env) : " + ", ".join(loosened),
        )
    applied = await _provider.set_config(config)
    if not applied:
        # Le provider a refuse la configuration (ex. coherence RiskGuard) : ne rien
        # persister sur disque et ne jamais renvoyer un echo trompeur de la requete.
        raise HTTPException(status_code=409, detail="Configuration refusée par le moteur de risque")
    applied_config = _provider.get_config()
    config_path = Path("config/runtime_config.json")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_name(config_path.name + ".tmp")
    tmp_path.write_text(applied_config.model_dump_json(indent=2), encoding="utf-8")
    tmp_path.replace(config_path)
    return applied_config


@router.post("/api/control/start", dependencies=[Depends(require_api_token)])
async def control_start() -> dict[str, Any]:
    ok = await _provider.control_start()
    return {"ok": ok}


@router.post("/api/control/pause", dependencies=[Depends(require_api_token)])
async def control_pause() -> dict[str, Any]:
    ok = await _provider.control_pause()
    return {"ok": ok}


@router.post("/api/control/kill-switch", dependencies=[Depends(require_api_token)])
async def control_kill_switch(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="JSON body must be an object")
    activate = body.get("activate", body.get("active", True))
    if not isinstance(activate, bool):
        raise HTTPException(status_code=422, detail="activate must be a boolean")
    ok = await _provider.control_kill_switch(activate)
    return {"ok": ok, "kill_switch": activate}


@router.post("/api/control/reset-consecutive-losses", dependencies=[Depends(require_api_token)])
async def control_reset_consecutive_losses() -> dict[str, Any]:
    """Remet a zero le compteur de SL consecutifs du bot et leve le gel des entrees.

    Fonctionne meme sans kill-switch actif. Les ancres de risque, le kill-switch et
    les positions ne sont pas modifies ; le bot reste en pause (Start explicite requis).
    """
    reset_fn = getattr(_provider, "control_reset_consecutive_losses", None)
    if not callable(reset_fn):
        raise HTTPException(status_code=503, detail="Consecutive losses reset unavailable")
    result = await reset_fn()
    if not isinstance(result, dict) or not result.get("ok"):
        raise HTTPException(status_code=503, detail="Consecutive losses reset failed")
    return result


@router.post("/api/control/reset-risk", dependencies=[Depends(require_api_token)])
async def control_reset_risk(request: Request) -> dict[str, Any]:
    """Remet les ancres de risque (day_start/peak) a l'equity courante.

    Par defaut le kill-switch n'est **pas** leve : un effacement du kill (y compris
    manuel) exige explicitement ``{"deactivate_kill": true}``. Le bot reste en pause
    (Start explicite requis) et aucune position n'est modifiee.
    """
    try:
        raw = await request.body()
        body = await request.json() if raw else {}
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="JSON body must be an object")
    clear_kill = body.get("deactivate_kill", False)
    if not isinstance(clear_kill, bool):
        raise HTTPException(status_code=422, detail="deactivate_kill must be a boolean")
    try:
        result = await _provider.control_reset_risk(clear_kill=clear_kill)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not result.get("ok"):
        raise HTTPException(status_code=503, detail="Risk anchors reset failed")
    return result


def _close_broker_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, BrokerOutcomeUnknownError):
        return HTTPException(
            status_code=409,
            detail={
                "error_code": "RECONCILIATION_REQUIRED",
                "message": "Close outcome unknown; reconcile broker state before retry",
                "reconciliation_required": True,
            },
        )
    return HTTPException(
        status_code=503,
        detail={"error_code": "BROKER_ERROR", "message": "Broker close failed"},
    )


@router.post("/api/positions/{ticket}/close", dependencies=[Depends(require_api_token)])
async def close_position(ticket: int) -> dict[str, Any]:
    try:
        ok = await _provider.close_position(ticket)
    except Exception as exc:
        raise _close_broker_http_error(exc) from exc
    if not ok:
        raise HTTPException(status_code=404, detail="Position not found")
    return {"ok": True}


@router.post("/api/positions/close-all", dependencies=[Depends(require_api_token)])
async def close_all_positions() -> dict[str, Any]:
    try:
        ok = await _provider.close_all_positions()
    except Exception as exc:
        raise _close_broker_http_error(exc) from exc
    return {"ok": ok}


@router.post("/api/positions/{ticket}/levels", dependencies=[Depends(require_api_token)])
async def modify_position_levels(ticket: int, request: ModifyLevelsRequest) -> ModifyLevelsResponse:
    if request.ticket != ticket:
        raise HTTPException(status_code=400, detail="Ticket mismatch")
    return await _provider.modify_position_levels(request)


@router.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket) -> None:
    await ws.accept()
    expected = configured_api_token()
    if expected is None:
        await ws.close(code=1008, reason="Authentication is not configured")
        return
    try:
        auth_message = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=5))
    except WebSocketDisconnect:
        return
    except (asyncio.TimeoutError, json.JSONDecodeError, RuntimeError):
        await ws.close(code=1008, reason="Authentication required")
        return
    supplied = auth_message.get("token") if isinstance(auth_message, dict) and auth_message.get("type") == "auth" else None
    if not isinstance(supplied, str) or not token_matches(supplied, expected):
        await ws.close(code=1008, reason="Unauthorized")
        return
    _ws_clients.add(ws)
    try:
        await ws.send_text(orjson.dumps({
            "topic": "init",
            "payload": {
                "account": _provider.get_account_snapshot().model_dump(mode="json"),
                "health": _provider.get_system_health().model_dump(mode="json"),
                "positions": [p.model_dump(mode="json") for p in _provider.get_positions()],
                "config": _provider.get_config().model_dump(mode="json"),
            },
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }).decode())
        timeframe = _provider.get_config().timeframe or "M5"
        for sym in _enabled_symbols(_provider):
            try:
                await ws.send_text(orjson.dumps({
                    "topic": "candles",
                    "payload": {"symbol": sym, "timeframe": timeframe, "candles": [c.model_dump(mode="json") for c in _provider.get_candles(sym, timeframe, 200)]},
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }).decode())
                await ws.send_text(orjson.dumps({
                    "topic": "signals",
                    "payload": {"symbol": sym, "signals": [s.model_dump(mode="json") for s in _provider.get_signals(sym, 50)]},
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }).decode())
            except Exception as e:
                log.warning(f"WS bulk {sym}: {e}")
        try:
            for entry in reversed(_provider.get_logs(100)):
                await ws.send_text(orjson.dumps({
                    "topic": "log",
                    "payload": entry.model_dump(mode="json"),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }).decode())
            if hasattr(_provider, "_equity_curve"):
                await ws.send_text(orjson.dumps({
                    "topic": "equity_curve",
                    "payload": list(_provider._equity_curve),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }).decode())
        except Exception as e:
            log.warning(f"WS bulk logs: {e}")
        try:
            await ws.send_text(orjson.dumps({
                "topic": "scanner",
                "payload": _safe_scanner_snapshot(_provider, limit=300),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }).decode())
        except Exception as e:
            log.warning(f"WS scanner init: {e}")
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.error(f"WebSocket error: {e}")
    finally:
        _ws_clients.discard(ws)


class RealTelemetryProvider(TelemetryProvider):
    def __init__(self, orchestrator, settings):
        self._orchestrator = orchestrator
        self._settings = settings
        self._callbacks: list[callable] = []
        self._running = False
        self._tasks: list[asyncio.Task] = []
        self._suffix = settings.exness_symbol_suffix or "c"
        self._base_to_display: dict[str, str] = {}
        self._alias_to_display: dict[str, str] = {}
        self._candles: dict[str, list[CandlePoint]] = {}
        self._signals_cache: dict[str, list[SignalMarker]] = {}
        self._logs: list[LogEntry] = []
        self._equity_curve: deque[float] = deque(maxlen=1000)
        self._last_signal_key: tuple | None = None
        self._last_error_seen: str | None = None
        self._log_file: str | None = getattr(settings, "log_file", None) or None
        self._log_offset: int = 0
        self._log_seeded: bool = False
        self._scan_last_seq: int = 0

    def _symbol_with_suffix(self, symbol: str) -> str:
        s = (symbol or "").upper().strip()
        suffix = (self._suffix or "").upper()
        if not s or not suffix:
            return s
        if s.endswith(suffix) and len(s) > len(suffix):
            return f"{s[:-len(suffix)]}{self._suffix}"
        return f"{s}{self._suffix}"

    def _configured_bases(self) -> list[str]:
        raw = getattr(self._settings, "symbol_list", None) or []
        bases: list[str] = []
        for sym in raw:
            base = str(sym or "").strip().upper()
            if base and base not in bases:
                bases.append(base)
        return bases

    async def _resolve_display_symbol(self, symbol: str) -> str:
        """Resout le symbole reellement utilise par le broker (cache base -> symbole affiche).

        Certains comptes Exness exposent des symboles plus specifiques que ``base + suffixe``
        (ex. EURUSDMc au lieu de EURUSDc). On aligne ainsi bougies/ticks/signaux sur les
        symboles bruts des positions pour que la charte s'affiche pour chaque position.
        """
        base = str(symbol or "").strip().upper()
        if not base:
            return ""
        if not hasattr(self, "_base_to_display") or self._base_to_display is None:
            self._base_to_display = {}
        if not hasattr(self, "_alias_to_display") or self._alias_to_display is None:
            self._alias_to_display = {}
        cached = self._base_to_display.get(base)
        if cached:
            return cached
        resolved = ""
        broker = getattr(self._orchestrator, "broker", None)
        resolver = getattr(broker, "resolve_symbol", None)
        if callable(resolver):
            try:
                candidate = await resolver(symbol)
                if candidate:
                    resolved = str(candidate).strip()
            except Exception:
                resolved = ""
        if resolved and resolved.upper() != base:
            display = resolved
        else:
            display = self._symbol_with_suffix(symbol)
        self._base_to_display[base] = display
        self._alias_to_display[base] = display
        if resolved:
            self._alias_to_display[resolved.upper()] = display
        self._alias_to_display[display.upper()] = display
        return display

    def _canonical_symbol(self, symbol: str) -> str:
        """Traduit un symbole brut/base vers la cle canonique partagee par l'UI."""
        raw_sym = str(symbol or "").strip()
        if not raw_sym:
            return ""
        up = raw_sym.upper()
        alias = (getattr(self, "_alias_to_display", None) or {}).get(up)
        if alias:
            return alias
        matched = ""
        for base in self._configured_bases():
            if up == base:
                matched = base
                break
            if up.startswith(base) and 0 < len(up) - len(base) <= 3 and len(base) > len(matched):
                matched = base
        if matched:
            cached = (getattr(self, "_base_to_display", None) or {}).get(matched)
            if cached:
                return cached
            if up != matched:
                # Symbole broker concret plus long que la base (ex: EURUSDMc) : on le garde tel quel.
                return raw_sym
            return self._symbol_with_suffix(raw_sym)
        return self._symbol_with_suffix(raw_sym)

    def get_symbols(self) -> list[str]:
        raw_symbols = getattr(self._settings, "symbol_list", None) or []
        resolved_cache = getattr(self, "_base_to_display", None) or {}
        result: list[str] = []
        for sym in raw_symbols:
            base = str(sym or "").strip().upper()
            if not base:
                continue
            display = resolved_cache.get(base) or self._symbol_with_suffix(sym)
            if display and display not in result:
                result.append(display)
        return result

    def get_bot_magic(self) -> int:
        try:
            return int(getattr(self._settings, "magic_number", 0) or 0)
        except (TypeError, ValueError):
            return 0

    async def get_history_deals(self, days: int = 30) -> list | None:
        broker = getattr(self._orchestrator, "broker", None)
        history = getattr(broker, "history_deals", None)
        if not callable(history):
            return None
        result = await history(days=max(1, int(days)))
        return list(result) if result is not None else []

    @property
    def kpi_source(self) -> str:
        return "real"

    def _emit_log_entry(self, entry: LogEntry) -> None:
        self._logs.insert(0, entry)
        del self._logs[1000:]
        self._notify({"topic": "log", "payload": entry.model_dump(mode="json")})

    def _add_log(self, level: LogLevel, source: str, message: str, metadata: dict | None = None) -> None:
        entry = LogEntry(timestamp=datetime.now(timezone.utc), level=level, source=source, message=message, metadata=metadata or {})
        self._emit_log_entry(entry)

    def _seed_log_tail(self, path: Path, max_entries: int = 200, max_bytes: int = 512 * 1024) -> None:
        """Charge un extrait récent du fichier bot.log (filtré du bruit watchdog) dans le flux."""
        try:
            size = path.stat().st_size
        except OSError:
            return
        start = max(0, size - max_bytes)
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                if start > 0:
                    fh.seek(start)
                    fh.readline()
                lines = fh.readlines()
                self._log_offset = fh.tell()
        except OSError:
            return
        entries: list[LogEntry] = []
        for line in lines:
            if any(noise in line for noise in _LOG_TAIL_NOISE):
                continue
            entry = _parse_bot_log_line(line)
            if entry is not None:
                entries.append(entry)
        for entry in entries[-max_entries:]:
            self._logs.insert(0, entry)
        del self._logs[1000:]
        for entry in entries[-max_entries:]:
            self._notify({"topic": "log", "payload": entry.model_dump(mode="json")})

    def _tail_log_file(self, path: Path) -> None:
        try:
            size = path.stat().st_size
            if size < self._log_offset:
                self._log_offset = 0
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                fh.seek(self._log_offset)
                while True:
                    pos = fh.tell()
                    line = fh.readline()
                    if not line:
                        break
                    if not line.endswith("\n"):
                        fh.seek(pos)
                        break
                    self._log_offset = fh.tell()
                    if any(noise in line for noise in _LOG_TAIL_NOISE):
                        continue
                    entry = _parse_bot_log_line(line)
                    if entry is not None:
                        self._emit_log_entry(entry)
        except OSError:
            pass

    def _notify(self, event: dict) -> None:
        for cb in self._callbacks:
            try:
                cb(event)
            except Exception:
                pass

    def _execution_mode_label(self) -> str:
        broker = self._orchestrator.broker
        if isinstance(broker, ReproduciblePaperBroker):
            return "paper"
        from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
        if isinstance(broker, ExnessMT5Bridge):
            return "MT5 observation" if bool(getattr(broker, "dry_run", False)) else "MT5 réel"
        return "simulation"

    def _scanner_recorder(self):
        return getattr(self._orchestrator, "scanner", None)

    def get_scanner_snapshot(self, limit: int = 200) -> dict:
        recorder = self._scanner_recorder()
        if recorder is None:
            return empty_scanner_snapshot()
        try:
            return recorder.snapshot(limit=limit)
        except Exception as exc:  # pragma: no cover
            log.warning("scanner snapshot error: %s", exc)
            return empty_scanner_snapshot()

    async def start(self) -> None:
        self._running = True
        recorder = self._scanner_recorder()
        self._scan_last_seq = int(getattr(recorder, "max_seq", 0) or 0) if recorder is not None else 0
        self._add_log(LogLevel.INFO, "System", f"RealTelemetryProvider démarré ({self._execution_mode_label()})")
        self._tasks = [
            asyncio.create_task(self._tick_loop()),
            asyncio.create_task(self._candle_loop()),
            asyncio.create_task(self._position_loop()),
            asyncio.create_task(self._log_loop()),
            asyncio.create_task(self._scan_loop()),
        ]
        log.info("RealTelemetryProvider started")

    async def stop(self) -> None:
        self._running = False
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        log.info("RealTelemetryProvider stopped")

    async def _tick_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(1)
                snap = self._orchestrator.state.snapshot()
                ticks = snap.get("ticks", {})
                for sym, tick in ticks.items():
                    sym_with_suffix = self._canonical_symbol(str(tick.get("symbol") or sym))
                    self._notify({
                        "topic": "tick",
                        "payload": {
                            "symbol": sym_with_suffix,
                            "bid": tick.get("bid", 0),
                            "ask": tick.get("ask", 0),
                            "time": tick.get("time", 0),
                            "spread_points": int(round((tick.get("ask", 0) - tick.get("bid", 0)) / (tick.get("point", 0.00001) or 0.00001))) if tick.get("point") else 0
                        }
                    })
                sig = snap.get("last_signal") or {}
                if sig.get("symbol") and sig.get("side") in ("BUY", "SELL"):
                    key = (sig.get("symbol"), sig.get("side"), round(float(sig.get("proba", 0) or 0), 4))
                    if key != self._last_signal_key:
                        self._last_signal_key = key
                        sym_s = self._canonical_symbol(sig["symbol"])
                        marker = SignalMarker(
                            time=int(datetime.now(timezone.utc).timestamp()),
                            signal=SignalType.BUY if sig["side"] == "BUY" else SignalType.SELL,
                            confidence=float(sig.get("confidence", sig.get("proba", 0)) or 0),
                            regime="ML",
                        )
                        self._signals_cache.setdefault(sym_s, []).append(marker)
                        self._signals_cache[sym_s] = self._signals_cache[sym_s][-100:]
                        self._notify({"topic": "signal", "payload": {"symbol": sym_s, **marker.model_dump(mode="json")}})
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(1)

    def _broker_ready(self) -> bool:
        state = getattr(self._orchestrator, "state", None)
        snapshot = getattr(state, "snapshot", None)
        if snapshot is None:
            return True
        try:
            snap = snapshot()
        except Exception:
            return False
        if not isinstance(snap, dict):
            return True
        return bool(snap.get("connected", True))

    async def _candle_loop(self) -> None:
        bulk_sent: set[str] = set()
        first_turn = True
        while self._running:
            try:
                if not self._broker_ready():
                    await asyncio.sleep(0.5)
                    continue
                if not first_turn:
                    await asyncio.sleep(15)
                first_turn = False
                for sym in self._settings.symbol_list:
                    sym_with_suffix = await self._resolve_display_symbol(sym)
                    try:
                        df = await self._orchestrator.broker.rates(sym, timeframe=self._settings.timeframe, count=200)
                    except Exception as e:
                        log.warning(f"rates {sym} (nouvelle tentative): {e}")
                        await asyncio.sleep(2)
                        try:
                            df = await self._orchestrator.broker.rates(sym, timeframe=self._settings.timeframe, count=200)
                        except Exception as e2:
                            log.warning(f"rates {sym}: {e2}")
                            continue
                    if df is None or df.empty:
                        continue
                    by_time: dict[int, CandlePoint] = {}
                    for _, row in df.iterrows():
                        t = row["time"]
                        ts = int(t.timestamp()) if hasattr(t, "timestamp") else int(t)
                        by_time[ts] = CandlePoint(
                            time=ts,
                            open=float(row["open"]),
                            high=float(row["high"]),
                            low=float(row["low"]),
                            close=float(row["close"]),
                            volume=float(row.get("tick_volume", row.get("volume", 0)) or 0),
                        )
                    candles = [by_time[k] for k in sorted(by_time)]
                    if not candles:
                        continue
                    previous = self._candles.get(sym_with_suffix, [])
                    previous_last = previous[-1].time if previous else None
                    self._candles[sym_with_suffix] = candles[-500:]
                    if sym_with_suffix not in bulk_sent:
                        bulk_sent.add(sym_with_suffix)
                        self._notify({"topic": "candles", "payload": {"symbol": sym_with_suffix, "candles": [c.model_dump(mode="json") for c in candles[-200:]]}})
                    elif candles[-1].time != previous_last:
                        self._notify({"topic": "candle", "payload": {"symbol": sym_with_suffix, **candles[-1].model_dump(mode="json")}})
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(5)

    async def _position_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(2)
                self._notify({"topic": "positions", "payload": [p.model_dump(mode="json") for p in self.get_positions()]})
                account = self.get_account_snapshot()
                if account.equity_standard:
                    self._equity_curve.append(float(account.equity_standard))
                self._notify({"topic": "account", "payload": account.model_dump(mode="json")})
                # Diffuse l'état de santé (kill-switch, lag, ping) pour que l'UI ne reste pas figée
                self._notify({"topic": "health", "payload": self.get_system_health().model_dump(mode="json")})
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(1)

    async def _scan_loop(self) -> None:
        """Diffuse en temps réel les nouvelles décisions du scanner (topic WS 'scan')."""
        while self._running:
            try:
                await asyncio.sleep(1.0)
                recorder = self._scanner_recorder()
                if recorder is None:
                    continue
                records = recorder.changes_since(self._scan_last_seq)
                if not records:
                    continue
                self._scan_last_seq = int(records[-1]["id"])
                self._notify({
                    "topic": "scan",
                    "payload": {"records": records[-60:], "stats": recorder.stats()},
                })
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(1)

    async def _log_loop(self) -> None:
        log_path = getattr(self, "_log_file", None)
        first = True
        while self._running:
            try:
                await asyncio.sleep(0.5 if first else 2)
                if log_path:
                    path = Path(log_path)
                    if path.exists():
                        if not getattr(self, "_log_seeded", False):
                            self._seed_log_tail(path)
                            self._log_seeded = True
                        else:
                            self._tail_log_file(path)
                first = False
                snap = self._orchestrator.state.snapshot()
                last_error = snap.get("last_error")
                if last_error and str(last_error) != self._last_error_seen:
                    self._last_error_seen = str(last_error)
                    self._add_log(LogLevel.ERROR, "Orchestrator", str(last_error))
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(5)

    def _account_mode(self, acc: dict) -> str:
        raw_mode = acc.get("trade_mode")
        mode = str(getattr(raw_mode, "value", raw_mode) or "UNKNOWN").upper()
        if mode == "REAL":
            return "REAL_CENT" if acc.get("is_cent") else "REAL_STANDARD"
        return mode if mode in ("DEMO", "REAL_CENT", "REAL_STANDARD", "UNKNOWN") else "UNKNOWN"

    def _current_price(self, snap: dict, pos: dict) -> float:
        ticks = snap.get("ticks", {}) or {}
        for key in (pos.get("symbol", ""), str(pos.get("symbol", "")).upper()):
            tick = ticks.get(key)
            if tick:
                side = str(pos.get("side", "BUY")).upper()
                return float(tick.get("bid", 0) or 0) if side == "BUY" else float(tick.get("ask", 0) or 0)
        for tick in ticks.values():
            if str(tick.get("symbol", "")).upper().startswith(str(pos.get("symbol", "")).upper()[:6]):
                side = str(pos.get("side", "BUY")).upper()
                return float(tick.get("bid", 0) or 0) if side == "BUY" else float(tick.get("ask", 0) or 0)
        return float(pos.get("price_open", 0) or 0)

    def _risk_pcts(self, acc: dict) -> tuple[float, float, float, float, float]:
        risk = getattr(self._orchestrator, "risk", None)
        equity = float(acc.get("equity", 0) or 0)
        day_start = float(getattr(risk, "day_start_equity", None) or acc.get("day_start_equity") or equity or 0)
        peak = float(getattr(risk, "peak_equity", None) or acc.get("peak_equity") or equity or 0)
        daily_raw = equity - day_start if day_start else 0.0
        daily_dd = max(0.0, (day_start - equity) / day_start * 100) if day_start > 0 else 0.0
        max_dd = max(0.0, (peak - equity) / peak * 100) if peak > 0 else 0.0
        return daily_raw, daily_dd, max_dd, day_start, peak

    def _risk_float(self, name: str, default: float = 0.0) -> float:
        risk = getattr(self._orchestrator, "risk", None)
        fn = getattr(risk, name, None)
        if not callable(fn):
            return default
        try:
            value = float(fn())
        except Exception:
            return default
        return value if math.isfinite(value) else default

    def get_account_snapshot(self) -> AccountSnapshot:
        snap = self._orchestrator.state.snapshot()
        acc = snap.get("account", {})
        dual = acc.get("dual", {})
        scale = 100.0 if acc.get("is_cent") else 1.0
        daily_raw, daily_dd, max_dd, day_start, peak = self._risk_pcts(acc)
        risk = getattr(self._orchestrator, "risk", None)
        equity = float(acc.get("equity", 0) or 0)
        raw_bot_pnl = getattr(risk, "bot_pnl_today", None)
        if isinstance(raw_bot_pnl, bool) or not isinstance(raw_bot_pnl, (int, float)) or not math.isfinite(float(raw_bot_pnl)):
            bot_pnl_raw = 0.0
        else:
            bot_pnl_raw = float(raw_bot_pnl)
        try:
            bot_consecutive = max(0, int(getattr(risk, "bot_consecutive_losses", 0) or 0)) if risk is not None else 0
        except (TypeError, ValueError):
            bot_consecutive = 0
        margin_used = float(acc.get("margin", 0) or 0)
        margin_level = equity / margin_used * 100.0 if margin_used > 0 and equity > 0 else None
        bot_guard_enabled = bool(getattr(getattr(self, "_settings", None), "risk_bot_guard_enabled", False))
        currency = str(acc.get("currency") or "").strip().upper() or "USD"
        return AccountSnapshot(
            login=acc.get("login", 0),
            server=acc.get("server", ""),
            account_mode=self._account_mode(acc),
            currency=currency,
            cent_scale=scale,
            balance_raw=acc.get("balance", 0),
            balance_standard=dual.get("balance", {}).get("standard", acc.get("balance", 0) / scale),
            equity_raw=acc.get("equity", 0),
            equity_standard=dual.get("equity", {}).get("standard", acc.get("equity", 0) / scale),
            margin_free_raw=acc.get("margin_free", 0),
            margin_used_raw=acc.get("margin", 0),
            margin_used_standard=acc.get("margin", 0) / scale,
            floating_pnl_raw=acc.get("profit", 0),
            floating_pnl_standard=dual.get("profit", {}).get("standard", acc.get("profit", 0) / scale),
            day_start_equity_raw=day_start,
            peak_equity_raw=peak,
            daily_pnl_raw=daily_raw,
            daily_pnl_standard=daily_raw / scale,
            daily_drawdown_pct=daily_dd,
            max_drawdown_pct=max_dd,
            bot_guard_enabled=bot_guard_enabled,
            bot_pnl_today_raw=bot_pnl_raw,
            bot_pnl_today_standard=bot_pnl_raw / scale,
            bot_daily_loss_pct=self._risk_float("bot_daily_loss_pct"),
            bot_drawdown_pct=self._risk_float("bot_drawdown_pct"),
            bot_consecutive_losses=bot_consecutive,
            account_margin_level_pct=margin_level,
        )

    def get_system_health(self) -> SystemHealth:
        snap = self._orchestrator.state.snapshot()
        import time as _time
        ticks = snap.get("ticks", {}) or {}
        newest = max((float(t.get("_ts", 0) or 0) for t in ticks.values()), default=0.0)
        ping = int(getattr(self._orchestrator.broker, "last_ping_ms", 0) or 0)
        risk = getattr(self._orchestrator, "risk", None)
        kill = bool(snap.get("kill_switch") or getattr(risk, "kill_switch", False))
        raw_reason = getattr(risk, "kill_reason", None) or snap.get("kill_reason")
        kill_reason = str(raw_reason) if (kill and raw_reason) else None
        actively_trading = bool(snap.get("connected") and snap.get("running") and not snap.get("paused") and not kill)
        # En pause / kill-switch le cycle de marche est volontairement gele : l'age du dernier
        # tick n'est pas une anomalie de flux, on le neutralise pour eviter les fausses alertes.
        tick_lag = int((_time.time() - newest) * 1000) if (newest and actively_trading) else 0
        from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
        broker = self._orchestrator.broker
        is_paper = isinstance(broker, ReproduciblePaperBroker)
        is_mt5 = isinstance(broker, ExnessMT5Bridge)
        connected = bool(snap.get("connected"))
        if kill:
            bot_state = BotState.KILL_SWITCH_ACTIVE
        elif not connected:
            bot_state = BotState.DEGRADED
        elif snap.get("running") and not snap.get("paused"):
            bot_state = BotState.RUNNING
        else:
            bot_state = BotState.PAUSED
        if is_paper:
            execution_mode = ExecutionMode.PAPER
        elif is_mt5 and not bool(getattr(broker, "dry_run", False)):
            execution_mode = ExecutionMode.LIVE_MT5
        else:
            execution_mode = ExecutionMode.OBSERVATION
        agent_names = []
        for agent in getattr(self._orchestrator, "agents", None) or []:
            name = type(agent).__name__
            agent_names.append(name[:-5] if name.endswith("Agent") else name)
        return SystemHealth(
            mt5_connected=is_mt5 and connected,
            algo_trading_enabled=bool(connected and snap.get("running", False) and not snap.get("paused", False) and not kill),
            bot_state=bot_state,
            execution_mode=execution_mode,
            kill_switch=kill,
            kill_reason=kill_reason,
            dry_run=execution_mode != ExecutionMode.LIVE_MT5,
            ping_ms=ping,
            tick_lag_ms=max(0, tick_lag),
            active_agents=agent_names,
        )

    def get_positions(self) -> list[PositionItem]:
        snap = self._orchestrator.state.snapshot()
        acc = snap.get("account", {}) or {}
        scale = 100.0 if acc.get("is_cent") else 1.0
        positions = snap.get("positions", [])
        result = []
        for p in positions:
            profit = float(p.get("profit", 0) or 0)
            open_time = None
            ts = int(p.get("time", 0) or 0)
            if ts > 0:
                open_time = datetime.fromtimestamp(ts, tz=timezone.utc)
            result.append(PositionItem(
                ticket=p.get("ticket", 0),
                symbol=self._canonical_symbol(p.get("symbol", "")),
                side=p.get("side", "BUY"),
                volume_lots=p.get("volume", 0),
                open_price=p.get("price_open", 0),
                current_price=self._current_price(snap, p),
                sl=p.get("sl"),
                tp=p.get("tp"),
                profit_raw=profit,
                profit_standard=profit / scale,
                ml_confidence=0,
                open_time=open_time,
                magic_number=p.get("magic", 0),
            ))
        return result

    def get_candles(self, symbol: str, timeframe: str, count: int) -> list[CandlePoint]:
        candles = list(self._candles.get(symbol, []))
        return candles[-count:] if count > 0 else candles

    def get_signals(self, symbol: str, count: int) -> list[SignalMarker]:
        signals = list(self._signals_cache.get(symbol, []))
        return signals[-count:] if count > 0 else signals

    def get_logs(self, count: int) -> list[LogEntry]:
        return self._logs[:count] if count > 0 else list(self._logs)

    def get_config(self) -> BotConfigPayload:
        return BotConfigPayload(
            symbol=self._settings.symbol_list[0] if self._settings.symbol_list else "EURUSD",
            symbol_suffix=self._suffix,
            symbols=self.get_symbols() or ["EURUSDc", "XAUUSDc", "BTCUSDc"],
            signal_engine_mode=getattr(self._settings, "signal_engine_mode", "OFF"),
            timeframe=self._settings.timeframe,
            risk_per_trade_pct=self._settings.risk_per_trade_pct,
            max_daily_loss_pct=self._settings.max_daily_loss_pct,
            max_drawdown_pct=self._settings.max_drawdown_pct,
            max_open_positions=self._settings.effective_max_open_positions,
            max_open_positions_auto=self._settings.max_open_positions_auto,
            max_positions_per_symbol=self._settings.max_positions_per_symbol,
            max_total_lots=self._settings.max_total_lots,
            max_margin_usage_pct=self._settings.max_margin_usage_pct,
            max_spread_points=self._settings.max_spread_points,
            max_spread_points_metals=self._settings.max_spread_points_metals,
            max_spread_points_crypto=self._settings.max_spread_points_crypto,
            real_cent_max_lot=self._settings.real_cent_max_lot,
            allow_min_lot_override=self._settings.allow_min_lot_override,
            stop_loss_points=self._settings.stop_loss_points,
            take_profit_points=self._settings.take_profit_points,
            sl_tp_profile=self._settings.sl_tp_profile,
            metals_stop_loss_points=self._settings.metals_stop_loss_points,
            metals_take_profit_points=self._settings.metals_take_profit_points,
            crypto_stop_loss_points=self._settings.crypto_stop_loss_points,
            crypto_take_profit_points=self._settings.crypto_take_profit_points,
            calibration=calibration_table(
                self._settings.stop_loss_points,
                self._settings.take_profit_points,
                metals_sl=self._settings.metals_stop_loss_points,
                metals_tp=self._settings.metals_take_profit_points,
                crypto_sl=self._settings.crypto_stop_loss_points,
                crypto_tp=self._settings.crypto_take_profit_points,
            ),
            ml_confidence_threshold=self._settings.ml_threshold,
            ml_model_path=self._settings.ml_model_path,
            magic_number=int(getattr(self._settings, "magic_number", 20261211)),
            allow_live_trading=self._settings.allow_live_trading,
            allow_real_cent_trading=self._settings.allow_real_cent_trading,
            dry_run=self._settings.dry_run,
            max_strategy_lots=self._settings.max_strategy_lots,
            risk_bot_guard_enabled=bool(getattr(self._settings, "risk_bot_guard_enabled", False)),
            risk_bot_max_daily_loss_pct=float(getattr(self._settings, "risk_bot_max_daily_loss_pct", 10.0)),
            risk_bot_max_drawdown_pct=float(getattr(self._settings, "risk_bot_max_drawdown_pct", 20.0)),
            risk_bot_max_consecutive_losses=int(getattr(self._settings, "risk_bot_max_consecutive_losses", 4)),
            account_kill_margin_level_pct=float(getattr(self._settings, "account_kill_margin_level_pct", 0.0)),
            account_kill_equity_drop_pct=float(getattr(self._settings, "account_kill_equity_drop_pct", 0.0)),
        )

    async def set_config(self, config: BotConfigPayload) -> bool:
        if config.max_daily_loss_pct >= config.max_drawdown_pct:
            # Coherence RiskGuard : le journalier doit rester strictement sous le drawdown max.
            self._add_log(
                LogLevel.RISK,
                "Config",
                "Configuration refusée : max_daily_loss_pct doit être strictement inférieur à max_drawdown_pct",
                {"max_daily_loss_pct": config.max_daily_loss_pct, "max_drawdown_pct": config.max_drawdown_pct},
            )
            return False
        s = self._settings
        s.risk_per_trade_pct = config.risk_per_trade_pct
        s.max_daily_loss_pct = config.max_daily_loss_pct
        s.max_drawdown_pct = config.max_drawdown_pct
        s.max_open_positions = config.max_open_positions
        if config.max_open_positions_auto is not None:
            s.max_open_positions_auto = config.max_open_positions_auto
        s.max_positions_per_symbol = config.max_positions_per_symbol
        s.max_total_lots = config.max_total_lots
        s.max_strategy_lots = config.max_strategy_lots
        s.max_margin_usage_pct = config.max_margin_usage_pct
        s.max_spread_points = config.max_spread_points
        s.max_spread_points_metals = config.max_spread_points_metals
        s.max_spread_points_crypto = config.max_spread_points_crypto
        s.real_cent_max_lot = config.real_cent_max_lot
        s.allow_min_lot_override = config.allow_min_lot_override
        s.stop_loss_points = int(config.stop_loss_points)
        s.take_profit_points = config.take_profit_points
        s.sl_tp_profile = config.sl_tp_profile
        s.metals_stop_loss_points = config.metals_stop_loss_points
        s.metals_take_profit_points = config.metals_take_profit_points
        s.crypto_stop_loss_points = config.crypto_stop_loss_points
        s.crypto_take_profit_points = config.crypto_take_profit_points
        s.ml_threshold = config.ml_confidence_threshold
        s.ml_model_path = config.ml_model_path
        s.timeframe = config.timeframe
        self._add_log(LogLevel.INFO, "Config", "Configuration mise à jour (provider réel)", config.model_dump(mode="json"))
        self._notify({"topic": "config", "payload": self.get_config().model_dump(mode="json")})
        return True

    async def control_start(self) -> bool:
        self._orchestrator.state.update(running=True, paused=False)
        self._add_log(LogLevel.INFO, "Control", "Bot démarré (Start)")
        self._notify({"topic": "health", "payload": self.get_system_health().model_dump(mode="json")})
        return True

    async def control_pause(self) -> bool:
        self._orchestrator.state.update(paused=True)
        self._add_log(LogLevel.INFO, "Control", "Bot mis en pause (nouvelles entrées suspendues)")
        self._notify({"topic": "health", "payload": self.get_system_health().model_dump(mode="json")})
        return True

    async def control_kill_switch(self, activate: bool) -> bool:
        if activate:
            self._orchestrator.state.update(kill_switch=True, running=False, paused=True)
            self._orchestrator.risk.activate_kill("manual")
            self._add_log(LogLevel.RISK, "Control", "Kill-switch activé manuellement")
        else:
            self._orchestrator.risk.deactivate_kill()
            # La reinitialisation ne relance jamais les entrees : le bot reste en pause
            # jusqu'a un Start explicite (cf. RUNBOOK).
            self._orchestrator.state.update(kill_switch=False, running=False, paused=True)
            self._add_log(LogLevel.RISK, "Control", "Kill-switch réinitialisé; bot maintenu en pause (Start requis)")
        self._notify({"topic": "health", "payload": self.get_system_health().model_dump(mode="json")})
        return True

    async def control_reset_risk(self, *, clear_kill: bool = True) -> dict[str, Any]:
        """Remet day_start/peak a l'equity courante et libere le kill-switch.

        Administrative uniquement : aucune position n'est fermee ni modifiee et le
        bot reste en pause jusqu'a un Start explicite.
        """
        risk = self._orchestrator.risk
        account = None
        try:
            account = await self._orchestrator.broker.account()
        except Exception:  # pragma: no cover - broker indisponible : on retombe sur le dernier snapshot
            account = None
        if account is None or float(getattr(account, "equity", 0) or 0) <= 0:
            account = getattr(risk, "_last_account", None)
        try:
            anchors = risk.reset_anchors(account, clear_kill=clear_kill)
        except ValueError as exc:
            self._add_log(LogLevel.ERROR, "Control", f"Réinitialisation des ancres de risque impossible: {exc}")
            return {"ok": False, "error": str(exc), "kill_switch": bool(getattr(risk, "kill_switch", True))}
        self._orchestrator.state.update(
            kill_switch=bool(risk.kill_switch),
            running=False,
            paused=True,
            day_start_equity=anchors["day_start_equity"],
            peak_equity=anchors["peak_equity"],
        )
        self._add_log(
            LogLevel.RISK,
            "Control",
            "Ancres de risque réinitialisées sur l'equity courante "
            f"({anchors['day_start_equity']:.2f}) ; kill-switch "
            f"{'réinitialisé' if clear_kill else 'inchangé'} ; bot maintenu en pause (Start requis)",
        )
        self._notify({"topic": "health", "payload": self.get_system_health().model_dump(mode="json")})
        try:
            snapshot = self.get_account_snapshot()
            self._notify({"topic": "account", "payload": snapshot.model_dump(mode="json")})
        except Exception:  # pragma: no cover
            pass
        return {"ok": True, "kill_switch": bool(risk.kill_switch), "anchors": anchors}

    async def control_reset_consecutive_losses(self) -> dict[str, Any]:
        """Remet a zero le compteur de SL consecutifs (sans toucher ancres ni kill)."""
        risk = self._orchestrator.risk
        reset_fn = getattr(risk, "reset_consecutive_losses", None)
        if not callable(reset_fn):
            return {"ok": False, "error": "consecutive losses reset unavailable"}
        try:
            result = reset_fn()
        except Exception as exc:  # pragma: no cover
            self._add_log(LogLevel.ERROR, "Control", f"Réinitialisation des SL consécutifs impossible: {exc}")
            return {"ok": False, "error": str(exc), "kill_switch": bool(getattr(risk, "kill_switch", True))}
        self._add_log(
            LogLevel.RISK,
            "Control",
            "Compteur de SL consécutifs réinitialisé (0, gel levé) ; kill-switch inchangé ; "
            "aucune nouvelle entrée sans Start explicite",
        )
        self._notify({"topic": "health", "payload": self.get_system_health().model_dump(mode="json")})
        try:
            snapshot = self.get_account_snapshot()
            self._notify({"topic": "account", "payload": snapshot.model_dump(mode="json")})
        except Exception:  # pragma: no cover
            pass
        return {"ok": True, **result}

    async def close_position(self, ticket: int) -> bool:
        positions = await self._orchestrator.broker.positions()
        target = next((p for p in positions if p.ticket == ticket), None)
        if target is None:
            return False
        result = await self._orchestrator.broker.close_position(target)
        if getattr(result, "reconciliation_required", False):
            raise BrokerOutcomeUnknownError(
                f"close outcome unknown for ticket={ticket}; reconcile broker state before retry"
            )
        ok = bool(getattr(result, "ok", result))
        if not ok:
            message = str(getattr(result, "message", "") or "")
            if message == "position_not_found":
                return False
            raise RuntimeError(f"close failed for ticket={ticket}: {message or 'broker rejected close'}")
        self._add_log(LogLevel.TRADE, "Control", f"Position fermée ticket={ticket}")
        return True

    async def close_all_positions(self) -> bool:
        positions = await self._orchestrator.broker.positions()
        magic = int(getattr(self._settings, "magic_number", 0) or 0)
        targets = [p for p in positions if int(getattr(p, "magic", 0) or 0) == magic]
        skipped = len(positions) - len(targets)
        if skipped:
            # Les positions manuelles (magic 0) ou d'un autre expert ne sont jamais
            # fermees par « Tout cloturer » : action explicite par ticket requise.
            self._add_log(
                LogLevel.INFO,
                "Control",
                f"{skipped} position(s) hors bot ignoree(s) par la cloture globale",
                {"skipped": skipped, "bot_magic": magic},
            )
        ok_all = True
        for p in targets:
            ok_all = await self.close_position(p.ticket) and ok_all
        return ok_all

    async def modify_position_levels(self, request: ModifyLevelsRequest) -> ModifyLevelsResponse:
        try:
            positions = await self._orchestrator.broker.positions()
            target = next((p for p in positions if p.ticket == request.ticket), None)
            if target is None:
                return ModifyLevelsResponse(
                    ok=False,
                    retcode=10016,
                    ticket=request.ticket,
                    sl=0,
                    tp=0,
                    rollback_to={},
                    error_code="POSITION_NOT_FOUND",
                    message="Position not found",
                )
            
            resolved = await self._orchestrator.broker.resolve_symbol(target.symbol)
            spec = await self._orchestrator.broker.spec(target.symbol)
            tick = await self._orchestrator.broker.tick(target.symbol)
            
            old_sl = float(target.sl or 0)
            old_tp = float(target.tp or 0)
            new_sl = request.sl if request.sl is not None else old_sl
            new_tp = request.tp if request.tp is not None else old_tp
            
            digits = spec.digits
            point = spec.point
            spread_pts = spec.spread_points
            min_dist = max(spec.stops_level * point, spread_pts * point)
            
            bid = tick.bid
            ask = tick.ask
            
            # Validate SL/TP
            if target.side.upper() == "BUY":
                if new_sl > 0 and not (new_sl < bid - min_dist):
                    return ModifyLevelsResponse(
                        ok=False,
                        retcode=10016,
                        ticket=request.ticket,
                        sl=old_sl,
                        tp=old_tp,
                        rollback_to={"sl": old_sl, "tp": old_tp},
                        error_code="STOPS_LEVEL_VIOLATION",
                        message=f"SL {new_sl} must be below bid - stops_level",
                    )
                if new_tp > 0 and not (new_tp > ask + min_dist):
                    return ModifyLevelsResponse(
                        ok=False,
                        retcode=10016,
                        ticket=request.ticket,
                        sl=old_sl,
                        tp=old_tp,
                        rollback_to={"sl": old_sl, "tp": old_tp},
                        error_code="STOPS_LEVEL_VIOLATION",
                        message=f"TP {new_tp} must be above ask + stops_level",
                    )
            else:  # SELL
                if new_sl > 0 and not (new_sl > ask + min_dist):
                    return ModifyLevelsResponse(
                        ok=False,
                        retcode=10016,
                        ticket=request.ticket,
                        sl=old_sl,
                        tp=old_tp,
                        rollback_to={"sl": old_sl, "tp": old_tp},
                        error_code="STOPS_LEVEL_VIOLATION",
                        message=f"SL {new_sl} must be above ask + stops_level",
                    )
                if new_tp > 0 and not (new_tp < bid - min_dist):
                    return ModifyLevelsResponse(
                        ok=False,
                        retcode=10016,
                        ticket=request.ticket,
                        sl=old_sl,
                        tp=old_tp,
                        rollback_to={"sl": old_sl, "tp": old_tp},
                        error_code="STOPS_LEVEL_VIOLATION",
                        message=f"TP {new_tp} must be below bid - stops_level",
                    )
            
            # Round to digits
            if new_sl > 0:
                new_sl = round(new_sl, digits)
            if new_tp > 0:
                new_tp = round(new_tp, digits)

            current_ref = bid if target.side.upper() == "BUY" else ask
            decision = self._orchestrator.risk.evaluate_levels_modify(target, new_sl, new_tp, spec, current_price=current_ref)
            if not decision.allowed:
                return ModifyLevelsResponse(
                    ok=False,
                    retcode=10016,
                    ticket=request.ticket,
                    sl=old_sl,
                    tp=old_tp,
                    rollback_to={"sl": old_sl, "tp": old_tp},
                    error_code="RISK_REJECTED",
                    message=";".join(decision.reasons),
                )

            # Use account converter for dual scale and broker-spec P&L helper
            snap = self._orchestrator.state.snapshot()
            acc = snap.get("account", {}) or {}
            is_cent = acc.get("is_cent", False)
            cent_scale = 100.0 if is_cent else 1.0

            impact_data = self._orchestrator.risk.impact_estimate(
                target, new_sl, new_tp, spec, cent_scale=cent_scale
            )
            impact = ImpactEstimate(**impact_data)
            
            self._notify({"topic": "position_levels_pending", "payload": {"request_id": request.request_id, "ticket": request.ticket, "symbol": target.symbol, "sl": new_sl, "tp": new_tp}})
            # Send modify request to MT5
            result = await self._orchestrator.broker.modify_position(request.ticket, new_sl, new_tp, resolved)
            
            if not result.ok:
                self._notify({"topic": "position_levels_rejected", "payload": {"request_id": request.request_id, "ticket": request.ticket, "symbol": target.symbol, "error_code": "MT5_REJECTED", "message": result.message or "MT5 rejected modification", "rollback_to": {"sl": old_sl, "tp": old_tp}}})
                return ModifyLevelsResponse(
                    ok=False,
                    retcode=result.retcode,
                    ticket=request.ticket,
                    sl=old_sl,
                    tp=old_tp,
                    rollback_to={"sl": old_sl, "tp": old_tp},
                    impact=impact,
                    error_code="MT5_REJECTED",
                    message=result.message or "MT5 rejected modification",
                )
            
            # Notify
            self._notify({
                "topic": "position_levels_updated",
                "payload": {
                    "request_id": request.request_id,
                    "ticket": request.ticket,
                    "symbol": target.symbol,
                    "sl": new_sl,
                    "tp": new_tp,
                    "impact": impact.model_dump(mode="json"),
                }
            })
            
            self._add_log(LogLevel.TRADE, "Control", f"SL/TP updated ticket={request.ticket}", {"sl": new_sl, "tp": new_tp})
            
            return ModifyLevelsResponse(
                ok=True,
                retcode=result.retcode,
                ticket=request.ticket,
                sl=new_sl,
                tp=new_tp,
                impact=impact,
                message="DRY_RUN simulated (not sent to MT5)" if getattr(result, "dry_run", False) else "SL/TP updated",
            )
        except Exception as e:
            log.warning(f"modify_position_levels {request.ticket}: {e}")
            self._add_log(LogLevel.ERROR, "Control", f"Erreur modification SL/TP ticket={request.ticket}: {e}")
            return ModifyLevelsResponse(
                ok=False,
                retcode=10016,
                ticket=request.ticket,
                sl=0,
                tp=0,
                rollback_to={},
                error_code="INTERNAL_ERROR",
                message=str(e),
            )

    def subscribe(self, callback) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def unsubscribe(self, callback) -> None:
        if callback in self._callbacks:
            self._callbacks.remove(callback)


_orchestrator_instance = None


async def startup_provider(use_fake: bool = True, settings=None) -> None:
    global _provider, _provider_started, _orchestrator_instance
    if not _provider_started:
        if use_fake:
            _provider = MockExnessCentStream()
            _provider.subscribe(_on_telemetry_event)
            await _provider.start()
        else:
            from src.main import BotOrchestrator
            from src.core.events import EventBus
            from src.core.state import AppState
            _orchestrator_instance = BotOrchestrator(settings, AppState(dry_run=settings.dry_run), EventBus())
            _provider = RealTelemetryProvider(_orchestrator_instance, settings)
            _provider.subscribe(_on_telemetry_event)
            await _provider.start()
            asyncio.create_task(_orchestrator_instance.run_forever())
        _provider_started = True


async def shutdown_provider() -> None:
    global _provider, _provider_started, _orchestrator_instance
    if _provider_started:
        await _provider.stop()
        if _orchestrator_instance:
            await _orchestrator_instance.stop()
        _provider_started = False


def set_real_provider(orchestrator, settings=None) -> None:
    global _provider, _orchestrator_instance
    if settings is None:
        from src.core.config import get_settings
        settings = get_settings()
    _orchestrator_instance = orchestrator
    _provider = RealTelemetryProvider(orchestrator, settings)
    _provider.subscribe(_on_telemetry_event)