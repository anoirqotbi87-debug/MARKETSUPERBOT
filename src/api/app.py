import json
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from src.api.routes import router as api_router, shutdown_provider, startup_provider
from src.core.config import get_settings

log = logging.getLogger(__name__)


def _apply_runtime_config(settings) -> None:
    path = Path("config/runtime_config.json")
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        log.warning("runtime_config.json illisible: %s", e)
        return
    from src.api.schemas import BotConfigPayload
    try:
        cfg = BotConfigPayload.model_validate(data)
    except Exception as e:
        log.warning("runtime_config.json invalide: %s", e)
        return
    settings.risk_per_trade_pct = cfg.risk_per_trade_pct
    settings.max_daily_loss_pct = cfg.max_daily_loss_pct
    settings.max_drawdown_pct = cfg.max_drawdown_pct
    settings.max_open_positions = cfg.max_open_positions
    if cfg.max_open_positions_auto is not None:
        settings.max_open_positions_auto = cfg.max_open_positions_auto
    settings.max_spread_points = cfg.max_spread_points
    settings.real_cent_max_lot = cfg.real_cent_max_lot
    settings.ml_threshold = cfg.ml_confidence_threshold
    settings.timeframe = cfg.timeframe
    settings.max_total_lots = cfg.max_total_lots
    settings.max_margin_usage_pct = cfg.max_margin_usage_pct
    settings.max_strategy_lots = cfg.max_strategy_lots
    settings.max_positions_per_symbol = cfg.max_positions_per_symbol
    settings.allow_min_lot_override = cfg.allow_min_lot_override
    settings.stop_loss_points = int(cfg.stop_loss_points)
    settings.take_profit_points = float(cfg.take_profit_points)
    settings.sl_tp_profile = cfg.sl_tp_profile
    settings.metals_stop_loss_points = getattr(cfg, "metals_stop_loss_points", None)
    settings.metals_take_profit_points = getattr(cfg, "metals_take_profit_points", None)
    settings.crypto_stop_loss_points = getattr(cfg, "crypto_stop_loss_points", None)
    settings.crypto_take_profit_points = getattr(cfg, "crypto_take_profit_points", None)
    if cfg.symbol_suffix:
        settings.exness_symbol_suffix = cfg.symbol_suffix


def _use_fake_provider(settings) -> bool:
    if getattr(settings, "use_paper_broker", False):
        return False
    env = os.environ.get("USE_FAKE_BROKER", "").strip().lower()
    if env in {"1", "true", "yes"}:
        return True
    if env in {"0", "false", "no"}:
        return False
    return bool(getattr(settings, "use_fake_broker", False))


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    _apply_runtime_config(settings)
    try:
        log_path = Path(settings.log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        root_logger = logging.getLogger()
        if not any(getattr(h, "baseFilename", "") == str(log_path.resolve()) for h in root_logger.handlers):
            file_handler = logging.FileHandler(log_path, encoding="utf-8")
            file_handler.setLevel(logging.INFO)
            file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
            root_logger.addHandler(file_handler)
            root_logger.setLevel(logging.INFO)
    except Exception as e:
        log.warning("log fichier indisponible: %s", e)
    await startup_provider(use_fake=_use_fake_provider(settings), settings=settings)
    try:
        yield
    finally:
        await shutdown_provider()


app = FastAPI(title="MARKETSUPERBOT Dashboard API", lifespan=lifespan)
app.include_router(api_router)

def _resolve_frontend_dir() -> Path:
    """Dossier du dashboard compile.

    Ordre : variable MSB_FRONTEND_DIR (lanceur Windows/installeur), puis frontend/dist
    relatif au repertoire courant (depot ou serveur), puis ressources PyInstaller.
    """
    candidates: list[Path] = []
    override = os.environ.get("MSB_FRONTEND_DIR", "").strip()
    if override:
        candidates.append(Path(override))
    candidates.append(Path("frontend/dist"))
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidates.append(Path(bundle) / "frontend_dist")
        candidates.append(Path(bundle) / "frontend" / "dist")
    for candidate in candidates:
        if (candidate / "index.html").exists():
            return candidate
    return candidates[0]


frontend_dir = _resolve_frontend_dir()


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
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    settings = get_settings()
    uvicorn.run(app, host=settings.api_host, port=settings.api_port, log_level=settings.log_level.lower())
