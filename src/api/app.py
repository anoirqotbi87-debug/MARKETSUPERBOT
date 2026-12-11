import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from src.api.routes import router as api_router, startup_provider, shutdown_provider
from src.core.cent import CentConverter
from src.core.config import get_settings
from src.core.events import EventBus
from src.core.models import OrderRequest, Side
from src.core.state import AppState
from src.main import BotOrchestrator

log = logging.getLogger(__name__)
settings = get_settings()
state = AppState(dry_run=settings.dry_run)
bus = EventBus()
orchestrator: BotOrchestrator | None = None
sockets: set[WebSocket] = set()


async def _broadcast_loop():
    q = bus.queue("*")
    while True:
        ev = await q.get()
        dead = []
        for ws in list(sockets):
            try:
                await ws.send_json(ev)
            except Exception:
                dead.append(ws)
        for ws in dead:
            sockets.discard(ws)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global orchestrator
    await startup_provider()
    orchestrator = BotOrchestrator(settings, state, bus)
    app.state.orchestrator = orchestrator
    task = asyncio.create_task(orchestrator.run_forever())
    btask = asyncio.create_task(_broadcast_loop())
    app.state.task = task
    app.state.broadcast_task = btask
    try:
        yield
    finally:
        btask.cancel()
        if orchestrator:
            await orchestrator.stop()
        task.cancel()
        await shutdown_provider()


app = FastAPI(title="MARKETSUPERBOT Dashboard API", lifespan=lifespan)

app.include_router(api_router)


@app.get("/state")
async def get_state():
    snap = state.snapshot()
    acct = snap.get("account", {})
    conv = CentConverter(acct.get("currency", "USD"), cent_mode=bool(acct.get("is_cent")))
    dual = {}
    for k in ("balance", "equity", "margin_free", "profit"):
        if k in acct:
            dual[k] = conv.dual(float(acct[k]))
    snap["dual"] = dual
    snap["converter"] = {"currency": conv.currency, "standard": conv.standard_currency, "scale": conv.scale, "is_cent": conv.cent_mode}
    return snap


@app.get("/account")
async def account():
    return state.snapshot().get("account", {})


@app.get("/positions")
async def positions():
    return state.snapshot().get("positions", [])


@app.get("/config")
async def config():
    return settings.model_dump(mode="json")


@app.post("/control/start")
async def start():
    state.update(running=True, paused=False)
    await bus.publish("control", {"action": "start"})
    return {"ok": True}


@app.post("/control/pause")
async def pause():
    state.update(paused=True)
    await bus.publish("control", {"action": "pause"})
    return {"ok": True}


@app.post("/control/kill")
async def kill(req: Request):
    body = await req.json() if req.headers.get("content-type", "").startswith("application/json") else {}
    if body.get("on", True):
        if orchestrator:
            orchestrator.risk.activate_kill()
        state.update(kill_switch=True, paused=True)
    else:
        if orchestrator:
            orchestrator.risk.deactivate_kill()
        state.update(kill_switch=False)
    return {"ok": True, "kill_switch": state.kill_switch}


@app.post("/trade/open")
async def trade_open(payload: dict):
    if orchestrator is None:
        return JSONResponse({"ok": False, "error": "orchestrator not ready"}, status_code=503)
    req = OrderRequest(symbol=payload.get("symbol", "EURUSD"), side=Side(payload.get("side", "BUY")), volume=float(payload.get("volume", 0.01)), stop_loss_points=float(payload.get("stop_loss_points", settings.stop_loss_points)), take_profit_points=float(payload.get("take_profit_points", settings.take_profit_points)), comment="MANUAL MARKETSUPERBOT", magic=settings.magic_number)
    result = await orchestrator.execute(req)
    return {"ok": result.ok, "retcode": result.retcode, "ticket": result.ticket, "volume": result.volume, "price": result.price, "message": result.message, "dry_run": result.dry_run}


@app.post("/trade/close")
async def trade_close(payload: dict):
    if orchestrator is None:
        return JSONResponse({"ok": False, "error": "not ready"}, status_code=503)
    ticket = int(payload.get("ticket", 0))
    pos_list = await orchestrator.broker.positions()
    for p in pos_list:
        if p.ticket == ticket:
            r = await orchestrator.broker.close_position(p)
            return {"ok": r.ok, "retcode": r.retcode, "ticket": r.ticket, "message": r.message}
    return JSONResponse({"ok": False, "error": "position not found"}, status_code=404)


@app.websocket("/ws/stream")
async def ws_stream(ws: WebSocket):
    await ws.accept()
    sockets.add(ws)
    try:
        await ws.send_json({"topic": "state.snapshot", "payload": state.snapshot()})
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        sockets.discard(ws)


frontend_dir = Path("frontend/dist")


@app.get("/")
async def index():
    p = frontend_dir / "index.html"
    if p.exists():
        return HTMLResponse(p.read_text(encoding="utf-8"))
    return HTMLResponse("""
<!doctype html>
<html><head><title>MARKETSUPERBOT</title></head>
<body style="font-family:system-ui;background:#0b0f14;color:#e6edf3;padding:2rem">
<h1>MARKETSUPERBOT Dashboard</h1>
<p>Frontend not built. Run <code>npm run build</code> in frontend directory.</p>
<p>API: <a href="/docs" style="color:#2f81f7">/docs</a> | WebSocket: <code>ws://localhost:8000/ws/telemetry</code></p>
</body></html>
""")


if frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")


@app.get("/app")
async def app_index():
    p = frontend_dir / "index.html"
    if p.exists():
        return HTMLResponse(p.read_text(encoding="utf-8"))
    return JSONResponse({"ok": False, "error": "frontend not built"}, status_code=404)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.api_host, port=settings.api_port, log_level=settings.log_level.lower())
