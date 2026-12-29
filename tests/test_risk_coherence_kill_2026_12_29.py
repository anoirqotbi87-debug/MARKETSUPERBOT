"""Coherence des seuils de risque et kill-switch intermediaire (2026-12-29).

Couvre :
- validation croisee max_daily_loss_pct < max_drawdown_pct (Settings + BotConfigPayload) ;
- raison du kill-switch persistee (manual / max_daily_loss / max_drawdown) ;
- expiration automatique au rollover UTC pour les kills declenches par RiskGuard ;
- persistance d'un kill manuel (ou herite sans raison) a travers le rollover ;
- reprise orchestrateur (refresh_state / sync_kill_from_state) apres expiration auto.
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.agents.agents import RiskGuardAgent
from src.api.routes import RealTelemetryProvider
from src.api.schemas import BotConfigPayload
from src.core.config import Settings
from src.core.models import AccountState, TradeMode
from src.main import BotOrchestrator
from src.risk.manager import RiskManager


def _account(equity: float = 1000.0) -> AccountState:
    return AccountState(
        login=123,
        server="test-server",
        currency="USD",
        trade_mode=TradeMode.DEMO,
        balance=equity,
        equity=equity,
        margin=0.0,
        margin_free=equity,
        connected=True,
    )


def _state_payload(account: AccountState, *, date_iso: str, kill_switch: bool, kill_reason=None, day_start=1000.0, peak=1000.0) -> dict:
    payload = {
        "version": 1,
        "account": RiskManager._account_key(account),
        "date": date_iso,
        "day_start_equity": day_start,
        "peak_equity": peak,
        "kill_switch": kill_switch,
    }
    if kill_reason is not None:
        payload["kill_reason"] = kill_reason
    return payload


class _Bus:
    def __init__(self):
        self.events = []

    async def publish(self, topic, payload):
        self.events.append((topic, payload))


class _State:
    def __init__(self, data=None):
        self.data = data or {}

    def snapshot(self):
        return dict(self.data)

    def update(self, **kwargs):
        self.data.update(kwargs)


class _Broker:
    def __init__(self, account: AccountState):
        self._account = account

    async def account(self):
        return self._account

    async def positions(self):
        return []


# --- Validation croisee des seuils ------------------------------------------


def test_settings_rejects_daily_loss_above_or_equal_drawdown():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, max_daily_loss_pct=25.0, max_drawdown_pct=15.0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, max_daily_loss_pct=10.0, max_drawdown_pct=10.0)
    ok = Settings(_env_file=None, max_daily_loss_pct=10.0, max_drawdown_pct=20.0)
    assert ok.max_daily_loss_pct == 10.0 and ok.max_drawdown_pct == 20.0
    defaults = Settings(_env_file=None)
    assert defaults.max_daily_loss_pct < defaults.max_drawdown_pct


def test_bot_config_payload_rejects_incoherent_thresholds():
    with pytest.raises(ValidationError):
        BotConfigPayload(max_daily_loss_pct=25.0, max_drawdown_pct=15.0)
    ok = BotConfigPayload(max_daily_loss_pct=10.0, max_drawdown_pct=20.0)
    assert ok.max_daily_loss_pct == 10.0 and ok.max_drawdown_pct == 20.0


@pytest.mark.asyncio
async def test_real_provider_set_config_refuses_incoherent_thresholds():
    provider = object.__new__(RealTelemetryProvider)
    provider._settings = Settings(_env_file=None)
    provider._suffix = "c"
    logs = []
    provider._add_log = lambda *args, **kwargs: logs.append(args)
    provider._notify = lambda *args, **kwargs: None
    incoherent = BotConfigPayload.model_construct(max_daily_loss_pct=25.0, max_drawdown_pct=15.0)
    ok = await provider.set_config(incoherent)
    assert ok is False
    assert provider._settings.max_daily_loss_pct == 2.0
    assert provider._settings.max_drawdown_pct == 5.0
    assert any("strictement inférieur" in str(a) for a in logs)


# --- Persistance de la raison du kill-switch --------------------------------


def test_kill_reason_persisted_and_restored_same_day(tmp_path):
    path = tmp_path / "risk.json"
    account = _account(950.0)
    today = datetime.now(timezone.utc).date().isoformat()
    path.write_text(
        json.dumps(_state_payload(account, date_iso=today, kill_switch=True, kill_reason="max_drawdown")),
        encoding="utf-8",
    )
    settings = Settings(_env_file=None, risk_state_path=str(path))
    manager = RiskManager(settings, state_path=str(path))
    assert manager.kill_switch is True
    assert manager.kill_reason == "max_drawdown"

    rolled = manager.update_day(account)
    assert rolled is False
    assert manager.kill_switch is True
    assert manager.kill_reason == "max_drawdown"
    assert manager.kill_auto_cleared is False


@pytest.mark.parametrize("reason", ["max_daily_loss", "max_drawdown"])
def test_auto_kill_expires_at_utc_rollover(tmp_path, reason):
    path = tmp_path / "risk.json"
    account = _account(950.0)
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    path.write_text(
        json.dumps(_state_payload(account, date_iso=yesterday, kill_switch=True, kill_reason=reason)),
        encoding="utf-8",
    )
    settings = Settings(_env_file=None, risk_state_path=str(path))
    manager = RiskManager(settings, state_path=str(path))
    assert manager.kill_switch is True and manager.kill_reason == reason

    rolled = manager.update_day(account)
    assert rolled is True
    assert manager.kill_switch is False
    assert manager.kill_reason is None
    assert manager.kill_auto_cleared is True
    assert manager.kill_auto_cleared_reason == reason
    assert manager.day_start_equity == 950.0 and manager.peak_equity == 950.0

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_switch"] is False and payload["kill_reason"] is None
    assert payload["date"] == datetime.now(timezone.utc).date().isoformat()

    # Un redemarrage le meme jour ne doit pas ressusciter le kill expiré.
    restarted = RiskManager(settings, state_path=str(path))
    assert restarted.kill_switch is False


@pytest.mark.parametrize("reason", [None, "manual"])
def test_manual_or_legacy_kill_survives_utc_rollover(tmp_path, reason):
    path = tmp_path / "risk.json"
    account = _account(950.0)
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    path.write_text(
        json.dumps(_state_payload(account, date_iso=yesterday, kill_switch=True, kill_reason=reason)),
        encoding="utf-8",
    )
    manager = RiskManager(Settings(_env_file=None, risk_state_path=str(path)), state_path=str(path))
    assert manager.kill_switch is True
    assert manager.kill_reason == "manual"

    rolled = manager.update_day(account)
    assert rolled is True
    assert manager.kill_switch is True
    assert manager.kill_reason == "manual"
    assert manager.kill_auto_cleared is False
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_switch"] is True and payload["kill_reason"] == "manual"


def test_invalid_kill_reason_in_state_is_rejected_fail_closed(tmp_path):
    path = tmp_path / "risk.json"
    account = _account()
    today = datetime.now(timezone.utc).date().isoformat()
    path.write_text(
        json.dumps(_state_payload(account, date_iso=today, kill_switch=True, kill_reason="bogus")),
        encoding="utf-8",
    )
    manager = RiskManager(Settings(_env_file=None, risk_state_path=str(path)), state_path=str(path))
    assert manager._state_error is True
    assert manager.kill_switch is False


def test_reset_anchors_clears_kill_reason(tmp_path):
    path = tmp_path / "risk.json"
    settings = Settings(_env_file=None, risk_state_path=str(path))
    account = _account(900.0)
    manager = RiskManager(settings, state_path=str(path))
    manager.update_day(account)
    manager.activate_kill("max_drawdown")
    assert manager.kill_reason == "max_drawdown"
    out = manager.reset_anchors(account, clear_kill=True)
    assert out["kill_switch"] is False
    assert manager.kill_reason is None
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_switch"] is False and payload["kill_reason"] is None


def test_activate_kill_unknown_reason_falls_back_to_manual():
    manager = RiskManager(Settings(_env_file=None), state_path=None)
    manager.activate_kill("something_else")
    assert manager.kill_switch is True
    assert manager.kill_reason == "manual"


# --- RiskGuard : transmet la raison -----------------------------------------


@pytest.mark.asyncio
async def test_risk_guard_activates_kill_with_reason(tmp_path):
    path = tmp_path / "risk.json"
    settings = Settings(_env_file=None, risk_state_path=str(path))
    account = _account(1000.0)
    risk = RiskManager(settings, state_path=str(path))
    risk.update_day(account)
    state = _State(
        {
            "running": True,
            "paused": False,
            "kill_switch": False,
            "account": {"equity": 970.0},
            "day_start_equity": risk.day_start_equity,
            "peak_equity": risk.peak_equity,
        }
    )
    bus = _Bus()
    agent = RiskGuardAgent(risk, state, bus, interval=0.01)
    task = asyncio.create_task(agent.run())
    try:
        for _ in range(50):
            if risk.kill_switch:
                break
            await asyncio.sleep(0.01)
    finally:
        agent.stop()
        await task
    assert risk.kill_switch is True
    assert risk.kill_reason == "max_daily_loss"
    assert state.data["kill_switch"] is True and state.data["paused"] is True and state.data["running"] is False
    assert any(topic == "risk.kill" and payload["reason"] == "max_daily_loss" for topic, payload in bus.events)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_switch"] is True and payload["kill_reason"] == "max_daily_loss"


# --- Orchestrateur : reprise apres expiration auto --------------------------


@pytest.mark.asyncio
async def test_refresh_state_auto_clears_expired_kill_and_resumes(tmp_path):
    path = tmp_path / "risk.json"
    settings = Settings(_env_file=None, risk_state_path=str(path))
    account = _account(1000.0)
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    path.write_text(
        json.dumps(_state_payload(account, date_iso=yesterday, kill_switch=True, kill_reason="max_daily_loss")),
        encoding="utf-8",
    )
    risk = RiskManager(settings, state_path=str(path))
    assert risk.kill_switch is True

    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.risk = risk
    orch.broker = _Broker(account)
    orch.state = _State({"running": False, "paused": True, "kill_switch": True, "trades_today": 12})
    orch.bus = _Bus()

    await orch.refresh_state()

    assert risk.kill_switch is False
    assert risk.day_start_equity == 1000.0 and risk.peak_equity == 1000.0
    assert orch.state.data["kill_switch"] is False
    assert orch.state.data["paused"] is False
    assert orch.state.data["running"] is True
    assert orch.state.data["trades_today"] == 0
    assert any(topic == "risk.kill_cleared" and payload.get("reason") == "max_daily_loss" for topic, payload in orch.bus.events)


def test_sync_kill_from_state_does_not_rearm_manual_kill_after_auto_clear(tmp_path):
    path = tmp_path / "risk.json"
    settings = Settings(_env_file=None, risk_state_path=str(path))
    account = _account(1000.0)
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    path.write_text(
        json.dumps(_state_payload(account, date_iso=yesterday, kill_switch=True, kill_reason="max_drawdown")),
        encoding="utf-8",
    )
    risk = RiskManager(settings, state_path=str(path))
    assert risk.update_day(account) is True
    assert risk.kill_switch is False and risk.kill_auto_cleared is True

    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.risk = risk
    orch.state = _State({"running": False, "paused": True, "kill_switch": True})
    orch.sync_kill_from_state()

    assert risk.kill_switch is False
    assert risk.kill_reason is None
    assert orch.state.data["kill_switch"] is False
    assert orch.state.data["paused"] is False
    assert orch.state.data["running"] is True


def test_sync_kill_from_state_still_mirrors_state_kill_into_risk():
    settings = Settings(_env_file=None)
    risk = RiskManager(settings, state_path=None)
    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.risk = risk
    orch.state = _State({"running": False, "paused": True, "kill_switch": True})
    orch.sync_kill_from_state()
    assert risk.kill_switch is True
    assert risk.kill_reason == "manual"
