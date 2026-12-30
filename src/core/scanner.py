"""Journal structuré des décisions de scan (scanner de trading).

Chaque évaluation d'un symbole par le cycle du bot produit exactement un
enregistrement :
- ``executed`` : ordre réellement accepté/exécuté par le courtier (ticket/volume/prix) ;
- ``rejected`` : signal évalué puis refusé (filtre stratégie, ML sous seuil, spread, RR,
  stops, RiskManager, marge, broker) ;
- ``blocked`` : signal valide mais retenu par une règle d'attente (cooldown après perte,
  réconciliation en attente, une entrée par bougie, pause, bot arrêté, kill-switch) ;
- ``failed`` : tentative d'ordre en échec/incertaine côté broker.

Buffer borné en mémoire, sans I/O ni impact sur la logique de trading.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any

STATUSES = ("executed", "rejected", "blocked", "failed")

_STRATEGY_PREFIX_CODES = (
    ("spread_too_high", "spread_too_high"),
    ("kill_switch_active", "kill_switch_active"),
    ("engine_off", "engine_off"),
    ("insufficient_bars", "insufficient_bars"),
)


def _clamp01(value: Any, default: float = 0.0) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    if f != f:  # NaN
        return default
    return max(0.0, min(1.0, f))


def infer_signal_side(side: str | None, reason: str | None) -> str | None:
    """Direction évaluée : côté réel, sinon déduit des marqueurs RULES_*/ML_REJECT_*."""
    if side:
        return str(side).upper()
    text = reason or ""
    if "RULES_BUY" in text or "ML_REJECT_BUY" in text:
        return "BUY"
    if "RULES_SELL" in text or "ML_REJECT_SELL" in text:
        return "SELL"
    return None


def classify_strategy_reason(reason: str | None) -> str:
    """Code normalisé d'un rejet produit par StrategyEngine.evaluate."""
    text = (reason or "").strip()
    if not text:
        return "no_direction"
    if "ML_REJECT_" in text:
        return "ml_confidence_low"
    if "adx_below_min" in text or "adx_unavailable" in text:
        return "adx_below_min"
    if "h1_trend_conflict" in text or "h1_unavailable" in text:
        return "h1_trend_conflict"
    if "outside_session" in text:
        return "outside_session"
    if "spread_cost_too_high" in text or "spread_cost_unavailable" in text:
        return "spread_cost_too_high"
    for prefix, code in _STRATEGY_PREFIX_CODES:
        if text.startswith(prefix):
            return code
    if "stops_invalid" in text or "sl_too_close" in text or "tp_too_close" in text:
        return "stops_invalid"
    if "rr_below_min" in text:
        return "rr_below_min"
    if "conf_below_min" in text:
        return "conf_below_min"
    if "RULES_BUY" in text or "RULES_SELL" in text:
        return "no_direction"
    return "no_direction"


def classify_risk_reason(message: str | None) -> str:
    """Code normalisé à partir du message d'OrderResult (raisons RiskManager/broker)."""
    text = (message or "").strip().lower()
    first = text.split(";")[0].strip()
    if not first:
        return "unknown"
    if "kill_switch" in first:
        return "kill_switch_active"
    if "max_spread" in first or first.startswith("spread_too_high"):
        return "spread_too_high"
    if "max_positions_per_symbol" in first or "max_open_positions" in first:
        return "max_positions_reached"
    if "max_total_lots" in first:
        return "max_total_lots"
    if "consecutive_losses" in first:
        return "bot_max_consecutive_losses"
    if "account_margin_level" in first:
        return "account_margin_level"
    if "account_equity_low" in first:
        return "account_equity_low"
    if "max_daily_loss" in first:
        return "max_daily_loss"
    if "max_drawdown" in first:
        return "max_drawdown"
    if "max_margin_usage" in first or "margin" in first:
        return "margin_limit"
    if "real_cent_max_trades" in first or "max_trades" in first:
        return "max_trades_per_day"
    if "risk_budget" in first or "min_lot" in first or "volume_below_min" in first or "loss_per_lot" in first:
        return "risk_budget"
    if "real_cent_not_allowed" in first or "live_trading_not_allowed" in first:
        return "live_trading_not_allowed"
    if "account_disconnected" in first or "account_trade_mode_unknown" in first or "account data unavailable" in first:
        return "account_unavailable"
    if "invalid_sl_tp" in first or "sl_too_close" in first or "tp_too_close" in first:
        return "stops_invalid"
    if "risk_state_invalid" in first:
        return "risk_state_invalid"
    if "spec_missing" in first:
        return "spec_missing"
    token = first.split(" ")[0][:40]
    return token or "unknown"


def _empty_stats(since: float = 0.0) -> dict[str, Any]:
    return {
        "scanned": 0,
        "executed": 0,
        "rejected": 0,
        "blocked": 0,
        "failed": 0,
        "signals": 0,
        "by_reason": {},
        "by_symbol": {},
        "last_execution": None,
        "last_record_ts": None,
        "since": float(since or 0.0),
    }


def empty_scanner_snapshot() -> dict[str, Any]:
    """Snapshot neutre quand aucun scanner n'est branché (mock, tests, orchestrateur absent)."""
    return {"records": [], "stats": _empty_stats(0.0), "max_seq": 0}


class ScanRecorder:
    """Buffer circulaire thread-safe des décisions de scan + statistiques agrégées."""

    def __init__(self, maxlen: int = 600, clock=time.time):
        self._clock = clock
        self._lock = threading.Lock()
        self._records: deque[dict[str, Any]] = deque(maxlen=max(1, int(maxlen)))
        self._seq = 0
        self._started_at = float(clock())
        self._stats = _empty_stats(self._started_at)

    @property
    def max_seq(self) -> int:
        with self._lock:
            return self._seq

    def record(
        self,
        *,
        symbol: str,
        status: str,
        reason_code: str,
        side: str | None = None,
        detail: str = "",
        confidence: float = 0.0,
        proba: float = 0.5,
        direction_proba: float | None = None,
        threshold: float = 0.62,
        spread_points: int = 0,
        ticket: int | None = None,
        volume: float | None = None,
        price: float | None = None,
        ts: float | None = None,
    ) -> dict[str, Any]:
        status = status if status in STATUSES else "rejected"
        now = float(ts if ts is not None else self._clock())
        clean_side = str(side).upper() if side else None
        with self._lock:
            self._seq += 1
            rec: dict[str, Any] = {
                "id": self._seq,
                "ts": round(now, 3),
                "symbol": str(symbol or ""),
                "side": clean_side,
                "status": status,
                "reason_code": str(reason_code or "unknown"),
                "detail": str(detail or "")[:400],
                "confidence": round(_clamp01(confidence), 4),
                "proba": round(_clamp01(proba, 0.5), 4),
                "direction_proba": round(_clamp01(direction_proba), 4) if direction_proba is not None else None,
                "threshold": round(_clamp01(threshold, 0.62), 4),
                "spread_points": int(spread_points or 0),
                "ticket": int(ticket) if ticket else None,
                "volume": round(float(volume), 4) if volume is not None else None,
                "price": float(price) if price else None,
            }
            self._records.append(rec)
            stats = self._stats
            stats["scanned"] += 1
            stats[status] += 1
            if rec["side"]:
                stats["signals"] += 1
            stats["by_reason"][rec["reason_code"]] = stats["by_reason"].get(rec["reason_code"], 0) + 1
            sym = stats["by_symbol"].setdefault(
                rec["symbol"],
                {
                    "scanned": 0,
                    "executed": 0,
                    "rejected": 0,
                    "blocked": 0,
                    "failed": 0,
                    "last_status": None,
                    "last_reason": None,
                    "last_ts": None,
                },
            )
            sym["scanned"] += 1
            sym[status] += 1
            sym["last_status"] = status
            sym["last_reason"] = rec["reason_code"]
            sym["last_ts"] = rec["ts"]
            stats["last_record_ts"] = rec["ts"]
            if status == "executed":
                stats["last_execution"] = dict(rec)
            return dict(rec)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            stats = self._stats
            return {
                "scanned": stats["scanned"],
                "executed": stats["executed"],
                "rejected": stats["rejected"],
                "blocked": stats["blocked"],
                "failed": stats["failed"],
                "signals": stats["signals"],
                "by_reason": dict(stats["by_reason"]),
                "by_symbol": {k: dict(v) for k, v in stats["by_symbol"].items()},
                "last_execution": dict(stats["last_execution"]) if stats["last_execution"] else None,
                "last_record_ts": stats["last_record_ts"],
                "since": stats["since"],
            }

    def changes_since(self, seq: int) -> list[dict[str, Any]]:
        """Enregistrements d'id > seq, du plus ancien au plus récent."""
        try:
            seq = int(seq or 0)
        except (TypeError, ValueError):
            seq = 0
        with self._lock:
            return [dict(r) for r in self._records if r["id"] > seq]

    def snapshot(self, limit: int = 200) -> dict[str, Any]:
        """Snapshot API/WS : records du plus récent au plus ancien, stats globales, max_seq."""
        try:
            limit = max(1, int(limit or 200))
        except (TypeError, ValueError):
            limit = 200
        with self._lock:
            records = list(self._records)
            selected = records[-limit:] if limit < len(records) else records
            selected = [dict(r) for r in reversed(selected)]
            stats = {
                "scanned": self._stats["scanned"],
                "executed": self._stats["executed"],
                "rejected": self._stats["rejected"],
                "blocked": self._stats["blocked"],
                "failed": self._stats["failed"],
                "signals": self._stats["signals"],
                "by_reason": dict(self._stats["by_reason"]),
                "by_symbol": {k: dict(v) for k, v in self._stats["by_symbol"].items()},
                "last_execution": dict(self._stats["last_execution"]) if self._stats["last_execution"] else None,
                "last_record_ts": self._stats["last_record_ts"],
                "since": self._stats["since"],
            }
            return {"records": selected, "stats": stats, "max_seq": self._seq}
