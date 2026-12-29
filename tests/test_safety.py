from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from src.api import routes
from src.api.routes import RealTelemetryProvider
from src.api.schemas import BotConfigPayload
from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
from src.core.config import Settings
from src.core.models import AccountState, OrderRequest, Side, SymbolSpec, TradeMode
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


def make_account(**overrides):
    values = {
        "currency": "USD",
        "trade_mode": TradeMode.DEMO,
        "balance": 10000.0,
        "equity": 10000.0,
        "margin": 0.0,
        "margin_free": 10000.0,
        "connected": True,
    }
    values.update(overrides)
    return AccountState(**values)


def make_request():
    return OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.01,
        stop_loss_points=150,
        take_profit_points=300,
    )


def make_bridge(account, **settings):
    bridge = ExnessMT5Bridge(Settings(_env_file=None, **settings), dry_run=False)
    bridge.account = AsyncMock(return_value=account)
    bridge.resolve_symbol = AsyncMock(return_value="EURUSD")
    bridge.spec = AsyncMock(return_value=EUR)
    return bridge


@pytest.mark.asyncio
async def test_config_route_rejects_protected_lock_changes(monkeypatch, tmp_path):
    class Provider:
        def __init__(self):
            self.called = False

        def get_config(self):
            return BotConfigPayload()

        async def set_config(self, config):
            self.called = True
            return True

    provider = Provider()
    monkeypatch.setattr(routes, "_provider", provider)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(HTTPException) as exc:
        await routes.set_config(BotConfigPayload(allow_live_trading=True))

    assert exc.value.status_code == 403
    assert provider.called is False
    assert not (tmp_path / "config/runtime_config.json").exists()


@pytest.mark.asyncio
async def test_config_route_preserves_omitted_locks(monkeypatch, tmp_path):
    class Provider:
        def __init__(self):
            self.config = None

        def get_config(self):
            return BotConfigPayload(
                allow_live_trading=True,
                allow_real_cent_trading=True,
                dry_run=False,
            )

        async def set_config(self, config):
            self.config = config
            return True

    provider = Provider()
    monkeypatch.setattr(routes, "_provider", provider)
    monkeypatch.chdir(tmp_path)

    result = await routes.set_config(BotConfigPayload(risk_per_trade_pct=0.25))

    assert result.allow_live_trading is True
    assert result.allow_real_cent_trading is True
    assert result.dry_run is False
    assert provider.config.risk_per_trade_pct == 0.25
    assert (tmp_path / "config/runtime_config.json").exists()


@pytest.mark.asyncio
async def test_real_provider_cannot_change_locks_directly():
    provider = object.__new__(RealTelemetryProvider)
    provider._settings = Settings(_env_file=None)
    provider._suffix = "c"
    provider._add_log = lambda *args, **kwargs: None
    provider._notify = lambda *args, **kwargs: None

    await provider.set_config(
        BotConfigPayload(
            allow_live_trading=True,
            allow_real_cent_trading=True,
            dry_run=False,
        )
    )

    assert provider._settings.allow_live_trading is False
    assert provider._settings.allow_real_cent_trading is False
    assert provider._settings.dry_run is True


@pytest.mark.asyncio
async def test_risk_manager_rejects_disconnected_account():
    manager = RiskManager(Settings(_env_file=None))

    decision = await manager.evaluate_order(
        make_request(),
        EUR,
        make_account(connected=False),
        [],
        margin_estimate=100.0,
    )

    assert decision.allowed is False
    assert decision.reasons == ["account_disconnected"]


@pytest.mark.asyncio
@pytest.mark.parametrize("margin", [None, 0.0, -1.0, float("nan"), float("inf")])
async def test_risk_manager_rejects_missing_or_invalid_margin(margin):
    manager = RiskManager(Settings(_env_file=None))

    decision = await manager.evaluate_order(
        make_request(),
        EUR,
        make_account(),
        [],
        margin_estimate=margin,
    )

    assert decision.allowed is False
    assert "margin_unavailable" in decision.reasons


@pytest.mark.asyncio
async def test_broker_blocks_real_orders_when_live_lock_is_disabled():
    bridge = make_bridge(make_account(trade_mode=TradeMode.REAL, connected=True))

    with pytest.raises(PermissionError, match="live trading is disabled"):
        await bridge.open_position(make_request())
    with pytest.raises(PermissionError, match="live trading is disabled"):
        await bridge.modify_position(1, 1.084, 1.087, "EURUSD")


@pytest.mark.asyncio
async def test_broker_blocks_real_cent_without_second_lock():
    bridge = make_bridge(
        make_account(trade_mode=TradeMode.REAL, is_cent=True, currency="USC", connected=True),
        allow_live_trading=True,
        allow_real_cent_trading=False,
    )

    with pytest.raises(PermissionError, match="real cent trading is disabled"):
        await bridge.open_position(make_request())


@pytest.mark.asyncio
async def test_broker_allows_real_cent_with_cent_lock_only():
    bridge = make_bridge(
        make_account(trade_mode=TradeMode.REAL, is_cent=True, currency="USC", connected=True),
        allow_live_trading=False,
        allow_real_cent_trading=True,
    )

    await bridge._enforce_real_trading_lock()


@pytest.mark.asyncio
async def test_broker_blocks_standard_real_with_only_cent_lock():
    bridge = make_bridge(
        make_account(trade_mode=TradeMode.REAL, connected=True),
        allow_live_trading=False,
        allow_real_cent_trading=True,
    )

    with pytest.raises(PermissionError, match="live trading is disabled"):
        await bridge._enforce_real_trading_lock()


@pytest.mark.asyncio
async def test_risk_allows_real_cent_with_cent_lock_only():
    manager = RiskManager(Settings(_env_file=None, allow_live_trading=False, allow_real_cent_trading=True))
    account = make_account(
        trade_mode=TradeMode.REAL,
        is_cent=True,
        currency="USC",
        balance=15000.0,
        equity=15000.0,
        margin_free=15000.0,
    )

    decision = await manager.evaluate_order(make_request(), EUR, account, [], margin_estimate=100.0)

    assert decision.allowed is True


@pytest.mark.asyncio
async def test_risk_blocks_standard_real_with_only_cent_lock():
    manager = RiskManager(Settings(_env_file=None, allow_live_trading=False, allow_real_cent_trading=True))
    account = make_account(trade_mode=TradeMode.REAL, connected=True)

    decision = await manager.evaluate_order(make_request(), EUR, account, [], margin_estimate=100.0)

    assert decision.allowed is False
    assert decision.reasons == ["live_trading_not_allowed"]
