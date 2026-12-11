import asyncio
import json
import logging
from datetime import datetime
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
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException, Request
from fastapi.responses import JSONResponse

from src.api.schemas import (
    AccountSnapshot,
    SystemHealth,
    PositionItem,
    CandlePoint,
    SignalMarker,
    LogEntry,
    BotConfigPayload,
    TelemetryMessage,
    HealthResponse,
    TradeResponse,
    ControlAction,
    ClosePositionRequest,
    BotState,
    ExecutionMode,
)
from src.api.provider import TelemetryProvider, MockExnessCentStream

log = logging.getLogger(__name__)

router = APIRouter()

_provider: TelemetryProvider = MockExnessCentStream()
_ws_clients: set[WebSocket] = set()
_provider_started = False


def get_provider() -> TelemetryProvider:
    return _provider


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
    asyncio.create_task(_broadcast(event))


_provider.subscribe(_on_telemetry_event)


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        ok=True,
        running=_provider.get_system_health().bot_state == BotState.RUNNING,
        kill_switch=_provider.get_system_health().bot_state == BotState.KILL_SWITCH_ACTIVE,
        dry_run=_provider.get_system_health().execution_mode != ExecutionMode.LIVE_MT5,
    )


@router.get("/api/state")
async def get_state() -> dict[str, Any]:
    account = _provider.get_account_snapshot()
    health = _provider.get_system_health()
    positions = _provider.get_positions()
    candles = {}
    for sym in ["EURUSDc", "XAUUSDc", "BTCUSDc"]:
        candles[sym] = [c.model_dump(mode="json") for c in _provider.get_candles(sym, "M1", 200)]
    signals = {}
    for sym in ["EURUSDc", "XAUUSDc", "BTCUSDc"]:
        signals[sym] = [s.model_dump(mode="json") for s in _provider.get_signals(sym, 50)]
    return {
        "account": account.model_dump(mode="json"),
        "health": health.model_dump(mode="json"),
        "positions": [p.model_dump(mode="json") for p in positions],
        "candles": candles,
        "signals": signals,
        "equity_curve": list(_provider._equity_curve) if hasattr(_provider, "_equity_curve") else [],
    }


@router.get("/api/config", response_model=BotConfigPayload)
async def get_config() -> BotConfigPayload:
    return _provider.get_config()


@router.post("/api/config", response_model=BotConfigPayload)
async def set_config(config: BotConfigPayload) -> BotConfigPayload:
    await _provider.set_config(config)
    config_path = Path("config/runtime_config.json")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(config.model_dump_json(indent=2), encoding="utf-8")
    return config


@router.post("/api/control/start")
async def control_start() -> dict[str, Any]:
    ok = await _provider.control_start()
    return {"ok": ok}


@router.post("/api/control/pause")
async def control_pause() -> dict[str, Any]:
    ok = await _provider.control_pause()
    return {"ok": ok}


@router.post("/api/control/kill-switch")
async def control_kill_switch(request: Request) -> dict[str, Any]:
    body = await request.json()
    activate = body.get("activate", True)
    ok = await _provider.control_kill_switch(activate)
    return {"ok": ok, "kill_switch": activate}


@router.post("/api/positions/{ticket}/close")
async def close_position(ticket: int) -> dict[str, Any]:
    ok = await _provider.close_position(ticket)
    if not ok:
        raise HTTPException(status_code=404, detail="Position not found")
    return {"ok": True}


@router.post("/api/positions/close-all")
async def close_all_positions() -> dict[str, Any]:
    ok = await _provider.close_all_positions()
    return {"ok": ok}


@router.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket) -> None:
    await ws.accept()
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
            "timestamp": datetime.utcnow().isoformat(),
        }).decode())
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.error(f"WebSocket error: {e}")
    finally:
        _ws_clients.discard(ws)


async def startup_provider() -> None:
    global _provider_started
    if not _provider_started:
        await _provider.start()
        _provider_started = True


async def shutdown_provider() -> None:
    global _provider_started
    if _provider_started:
        await _provider.stop()
        _provider_started = False