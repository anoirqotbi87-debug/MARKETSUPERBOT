import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.agents.agents import HealthWatchdogAgent, LogRetentionAgent, RiskGuardAgent
from src.api.app import _apply_runtime_config, _use_fake_provider
from src.api.routes import RealTelemetryProvider
from src.api.schemas import BotConfigPayload, ModifyLevelsRequest
from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
from src.brokers.mt5_exness.fake import FakeBroker
from src.core.config import Settings
from src.core.models import AccountState, OrderRequest, OrderResult, Position, Side, SymbolSpec, Tick, TradeMode
from src.risk.manager import RiskManager

EUR = SymbolSpec(
    symbol="EURUSD",
    base_symbol="EURUSD",
    digits=5,
    point=0.00001,
    volume_min=0.01,
    volume_max=50,
    volume_step=0.01,
    trade_contract_size=100000,
    stops_level=20,
    spread_points=15,
    trade_tick_value=1.0,
    trade_tick_size=0.00001,
)


def demo_account():
    return AccountState(
        login=123,
        server="test-server",
        currency="USD",
        trade_mode=TradeMode.DEMO,
        balance=10000.0,
        equity=10000.0,
        margin=0.0,
        margin_free=10000.0,
        connected=True,
    )


def eur_request():
    return OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.01,
        stop_loss_points=150,
        take_profit_points=300,
        entry_price=1.085,
    )


@pytest.mark.asyncio
async def test_future_dated_risk_state_blocks_orders_after_restore(tmp_path):
    account = demo_account()
    future_date = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
    path = tmp_path / "risk.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "account": RiskManager._account_key(account),
                "date": future_date,
                "day_start_equity": 10000.0,
                "peak_equity": 10000.0,
            }
        ),
        encoding="utf-8",
    )
    manager = RiskManager(Settings(_env_file=None), state_path=str(path))

    decision = await manager.evaluate_order(eur_request(), EUR, account, [], margin_estimate=100.0, trades_today=0)

    assert manager._state_error is True
    assert decision.allowed is False
    assert decision.reasons == ["risk_state_invalid"]


@pytest.mark.parametrize(
    "payload",
    [
        {"risk_per_trade_pct": -5},
        {"risk_per_trade_pct": 0},
        {"max_daily_loss_pct": 0},
        {"max_drawdown_pct": 200},
        {"max_open_positions": 0},
        {"max_positions_per_symbol": 0},
        {"max_total_lots": 0},
        {"max_strategy_lots": -1},
        {"max_margin_usage_pct": 150},
        {"max_spread_points": -1},
        {"real_cent_max_lot": 0},
        {"stop_loss_points": 0},
        {"take_profit_points": 0},
        {"metals_stop_loss_points": -10},
        {"crypto_take_profit_points": 0},
        {"ml_confidence_threshold": 99},
        {"sl_tp_profile": "INVALID"},
    ],
)
def test_bot_config_payload_rejects_invalid_values(payload):
    with pytest.raises(ValidationError):
        BotConfigPayload(**payload)


def test_bot_config_payload_normalizes_timeframe_and_profile():
    payload = BotConfigPayload(timeframe=" m15 ", sl_tp_profile=" metals ")
    assert payload.timeframe == "M15"
    assert payload.sl_tp_profile == "METALS"


def test_use_fake_provider_respects_settings_when_env_absent(monkeypatch):
    monkeypatch.delenv("USE_FAKE_BROKER", raising=False)
    fake_settings = Settings(_env_file=None, use_fake_broker=True, dry_run=True)
    bridge_settings = Settings(_env_file=None, use_fake_broker=False, dry_run=True)
    assert _use_fake_provider(fake_settings) is True
    assert _use_fake_provider(bridge_settings) is False
    assert _use_fake_provider(Settings(_env_file=None, use_fake_broker=False, dry_run=False)) is False


def test_use_fake_provider_env_overrides_settings(monkeypatch):
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    assert _use_fake_provider(Settings(_env_file=None, use_fake_broker=False, dry_run=False)) is True
    monkeypatch.setenv("USE_FAKE_BROKER", "false")
    assert _use_fake_provider(Settings(_env_file=None, use_fake_broker=True, dry_run=True)) is False


def test_apply_runtime_config_applies_strategy_settings_without_unlocking(tmp_path, monkeypatch):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "runtime_config.json").write_text(
        json.dumps(
            {
                "max_strategy_lots": 0.25,
                "allow_min_lot_override": True,
                "allow_live_trading": True,
                "allow_real_cent_trading": True,
                "dry_run": False,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    settings = Settings(_env_file=None)
    _apply_runtime_config(settings)
    assert settings.max_strategy_lots == 0.25
    assert settings.allow_min_lot_override is True
    assert settings.allow_live_trading is False
    assert settings.allow_real_cent_trading is False
    assert settings.dry_run is True


@pytest.mark.asyncio
async def test_real_provider_config_roundtrips_max_strategy_lots():
    provider = object.__new__(RealTelemetryProvider)
    provider._settings = Settings(_env_file=None)
    provider._suffix = "c"
    provider._add_log = lambda *args, **kwargs: None
    provider._notify = lambda *args, **kwargs: None

    await provider.set_config(BotConfigPayload(max_strategy_lots=0.25, allow_min_lot_override=True))
    config = provider.get_config()

    assert provider._settings.max_strategy_lots == 0.25
    assert provider._settings.allow_min_lot_override is True
    assert config.max_strategy_lots == 0.25
    assert config.allow_min_lot_override is True


def make_health_provider(broker, agents=None):
    snapshot = {
        "connected": True,
        "running": True,
        "paused": False,
        "kill_switch": False,
        "ticks": {},
    }
    orchestrator = SimpleNamespace(
        broker=broker,
        state=SimpleNamespace(snapshot=lambda: snapshot),
        risk=SimpleNamespace(kill_switch=False),
        agents=agents if agents is not None else [
            HealthWatchdogAgent(None, None),
            RiskGuardAgent(None, None, None),
            LogRetentionAgent("logs"),
        ],
    )
    return RealTelemetryProvider(orchestrator, SimpleNamespace(exness_symbol_suffix="c"))


def test_health_reports_dry_run_bridge_as_observation_not_live():
    bridge = ExnessMT5Bridge(Settings(_env_file=None, dry_run=True), dry_run=True)
    health = make_health_provider(bridge).get_system_health()

    assert health.execution_mode.value == "OBSERVATION"
    assert health.mt5_connected is True
    assert health.active_agents == ["HealthWatchdog", "RiskGuard", "LogRetention"]


def test_health_reports_live_bridge_as_live_mt5():
    bridge = ExnessMT5Bridge(Settings(_env_file=None, dry_run=False), dry_run=False)
    health = make_health_provider(bridge).get_system_health()

    assert health.execution_mode.value == "LIVE_MT5"
    assert health.mt5_connected is True


def test_health_does_not_claim_mt5_for_fake_broker():
    health = make_health_provider(FakeBroker()).get_system_health()

    assert health.execution_mode.value == "OBSERVATION"
    assert health.mt5_connected is False


class ModifyBrokerStub:
    def __init__(self):
        self.position = Position(
            ticket=1,
            symbol="EURUSDc",
            side="BUY",
            volume=0.01,
            price_open=1.07437,
            sl=1.07237,
            tp=1.07837,
            time=0,
        )

    async def positions(self):
        return [self.position]

    async def resolve_symbol(self, symbol):
        return "EURUSDc"

    async def spec(self, symbol):
        return EUR

    async def tick(self, symbol):
        return Tick(symbol="EURUSDc", bid=1.07600, ask=1.07602, point=EUR.point)

    async def modify_position(self, ticket, sl, tp, symbol):
        return OrderResult(ok=True, retcode=10009, ticket=ticket)


class ModifyRiskStub:
    kill_switch = False

    def __init__(self):
        self.impact_calls = []

    def evaluate_levels_modify(self, position, new_sl, new_tp, spec, current_price=None):
        return SimpleNamespace(allowed=True, reasons=["ok"])

    def impact_estimate(self, position, new_sl, new_tp, spec, cent_scale=1.0):
        self.impact_calls.append((position.ticket, new_sl, new_tp, cent_scale))
        return {
            "estimated_loss_raw": 10.0,
            "estimated_loss_standard": 0.1,
            "estimated_profit_raw": 20.0,
            "estimated_profit_standard": 0.2,
        }


@pytest.mark.asyncio
async def test_modify_levels_uses_risk_impact_estimate_with_cent_scale():
    risk = ModifyRiskStub()
    orchestrator = SimpleNamespace(
        broker=ModifyBrokerStub(),
        risk=risk,
        state=SimpleNamespace(snapshot=lambda: {"account": {"is_cent": True, "currency": "USC"}}),
    )
    provider = object.__new__(RealTelemetryProvider)
    provider._orchestrator = orchestrator
    provider._callbacks = []
    provider._add_log = lambda *args, **kwargs: None
    provider._notify = lambda *args, **kwargs: None
    request = ModifyLevelsRequest(
        ticket=1,
        request_id="req-1",
        symbol="EURUSDc",
        sl=1.07500,
        tp=1.07837,
        client_timestamp="2026-12-28T00:00:00Z",
    )

    response = await provider.modify_position_levels(request)

    assert response.ok is True
    assert response.impact is not None
    assert response.impact.estimated_loss_raw == 10.0
    assert response.impact.estimated_loss_standard == 0.1
    assert response.impact.estimated_profit_standard == 0.2
    assert risk.impact_calls == [(1, 1.075, 1.07837, 100.0)]
