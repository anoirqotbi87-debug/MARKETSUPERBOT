"""Exposition explicite des ancrages de risque et du contexte kill-switch (2026-12-29).

Couvre :
- AccountSnapshot.day_start_equity_raw / peak_equity_raw refletent les ancres du RiskManager ;
- fallback sur les ancres fournies par le snapshot compte si le RiskManager ne les a pas encore ;
- SystemHealth expose kill_switch / kill_reason / dry_run dans /api/state comme dans /api/health.
"""

from types import SimpleNamespace

from src.api.routes import RealTelemetryProvider
from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
from src.core.config import Settings
from src.api.schemas import BotState, ExecutionMode


def _provider(snapshot: dict, risk=None, broker=None) -> RealTelemetryProvider:
    provider = object.__new__(RealTelemetryProvider)
    provider._settings = Settings(_env_file=None)
    provider._suffix = "c"
    provider._orchestrator = SimpleNamespace(
        state=SimpleNamespace(snapshot=lambda: dict(snapshot)),
        risk=risk,
        broker=broker or SimpleNamespace(last_ping_ms=12),
        agents=[],
    )
    return provider


def _account_snapshot(equity: float = 90436.0) -> dict:
    return {
        "connected": True,
        "running": True,
        "paused": False,
        "kill_switch": False,
        "ticks": {},
        "account": {
            "login": 458149609,
            "server": "Exness-MT5Real50",
            "trade_mode": "REAL",
            "is_cent": True,
            "currency": "USC",
            "balance": 124653.0,
            "equity": equity,
            "margin_free": 80000.0,
            "margin": 10000.0,
            "profit": -34217.0,
        },
    }


def test_account_snapshot_exposes_explicit_risk_anchors():
    risk = SimpleNamespace(day_start_equity=85868.0, peak_equity=119796.0)
    snap = _provider(_account_snapshot(), risk=risk).get_account_snapshot()

    assert snap.day_start_equity_raw == 85868.0
    assert snap.peak_equity_raw == 119796.0
    assert snap.daily_pnl_raw == 90436.0 - 85868.0
    assert snap.daily_drawdown_pct == 0.0
    assert snap.max_drawdown_pct == (119796.0 - 90436.0) / 119796.0 * 100

    payload = snap.model_dump(mode="json")
    assert payload["day_start_equity_raw"] == 85868.0
    assert payload["peak_equity_raw"] == 119796.0


def test_account_snapshot_falls_back_to_snapshot_anchors_without_risk_manager():
    snapshot = _account_snapshot(equity=90000.0)
    snapshot["account"]["day_start_equity"] = 100000.0
    snapshot["account"]["peak_equity"] = 120000.0
    snap = _provider(snapshot, risk=None).get_account_snapshot()

    assert snap.day_start_equity_raw == 100000.0
    assert snap.peak_equity_raw == 120000.0
    assert snap.daily_pnl_raw == -10000.0
    assert snap.daily_drawdown_pct == 10.0
    assert snap.max_drawdown_pct == 25.0


def test_system_health_exposes_kill_switch_reason_and_dry_run():
    snapshot = _account_snapshot()
    snapshot.update({"kill_switch": True, "running": False, "paused": True})
    risk = SimpleNamespace(kill_switch=True, kill_reason="max_drawdown")
    health = _provider(snapshot, risk=risk).get_system_health()

    assert health.bot_state is BotState.KILL_SWITCH_ACTIVE
    assert health.kill_switch is True
    assert health.kill_reason == "max_drawdown"
    assert health.dry_run is True
    assert health.execution_mode is ExecutionMode.OBSERVATION

    payload = health.model_dump(mode="json")
    assert payload["kill_switch"] is True
    assert payload["kill_reason"] == "max_drawdown"
    assert payload["dry_run"] is True


def test_system_health_live_mt5_is_not_dry_run_and_hides_stale_reason_when_inactive():
    bridge = ExnessMT5Bridge(Settings(_env_file=None, dry_run=False), dry_run=False)
    snapshot = _account_snapshot()
    snapshot.update({"kill_switch": False})
    risk = SimpleNamespace(kill_switch=False, kill_reason="max_drawdown")
    health = _provider(snapshot, risk=risk, broker=bridge).get_system_health()

    assert health.execution_mode is ExecutionMode.LIVE_MT5
    assert health.kill_switch is False
    assert health.kill_reason is None
    assert health.dry_run is False
