import json
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import HTTPException

from src.api import routes
from src.api.routes import RealTelemetryProvider
from src.api.schemas import AccountSnapshot
from src.brokers.mt5_exness.bridge import BrokerOutcomeUnknownError, ExnessMT5Bridge
from src.core.config import Settings
from src.core.models import AccountState, OrderResult, OrderStatus, Position, SymbolSpec, Tick, TradeMode
from src.core.state import AppState
from src.main import BotOrchestrator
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


def make_provider(snapshot, broker=None):
    orchestrator = SimpleNamespace(
        broker=broker if broker is not None else SimpleNamespace(last_ping_ms=0),
        state=SimpleNamespace(snapshot=lambda: snapshot),
        risk=SimpleNamespace(kill_switch=False),
    )
    return RealTelemetryProvider(orchestrator, SimpleNamespace(exness_symbol_suffix="c"))


class RequestStub:
    def __init__(self, payload):
        self.payload = payload

    async def json(self):
        return self.payload


class KillProviderStub:
    def __init__(self):
        self.calls = []

    async def control_kill_switch(self, activate):
        self.calls.append(activate)
        return True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"activate": []},
        {"activate": 0},
        {"activate": "false"},
        [],
    ],
)
async def test_kill_switch_route_rejects_non_boolean_payloads(monkeypatch, payload):
    provider = KillProviderStub()
    monkeypatch.setattr(routes, "_provider", provider)

    with pytest.raises(HTTPException) as exc:
        await routes.control_kill_switch(RequestStub(payload))

    assert exc.value.status_code == 422
    assert provider.calls == []


@pytest.mark.asyncio
async def test_kill_switch_route_preserves_boolean_alias(monkeypatch):
    provider = KillProviderStub()
    monkeypatch.setattr(routes, "_provider", provider)

    result = await routes.control_kill_switch(RequestStub({"active": False}))

    assert result == {"ok": True, "kill_switch": False}
    assert provider.calls == [False]


@pytest.mark.asyncio
async def test_refresh_state_keeps_last_snapshot_when_broker_unavailable():
    """Une erreur broker transitoire marque la connexion perdue sans remettre le compte a zero."""

    class DisconnectedBroker:
        async def account(self):
            return AccountState(currency="USD", trade_mode=TradeMode.DEMO, connected=False)

    orchestrator = BotOrchestrator.__new__(BotOrchestrator)
    orchestrator.broker = DisconnectedBroker()
    orchestrator.state = AppState(
        running=True,
        connected=True,
        account={"equity": 9000.0},
        positions=[{"ticket": 1}],
    )
    orchestrator.risk = RiskManager(Settings(_env_file=None, risk_state_path=None))

    await orchestrator.refresh_state()

    snapshot = orchestrator.state.snapshot()
    assert snapshot["connected"] is False
    assert "account data unavailable" in snapshot["last_error"]
    assert snapshot["account"] == {"equity": 9000.0}
    assert snapshot["positions"] == [{"ticket": 1}]


def test_health_does_not_trust_stale_account_when_disconnected():
    provider = make_provider(
        {
            "running": True,
            "paused": False,
            "connected": False,
            "account": {"equity": 9000.0, "trade_mode": "DEMO"},
            "positions": [{"ticket": 1}],
            "ticks": {},
            "kill_switch": False,
        }
    )

    health = provider.get_system_health()

    assert health.mt5_connected is False
    assert health.algo_trading_enabled is False
    assert health.bot_state.value == "DEGRADED"


@pytest.mark.parametrize("mode", ["UNKNOWN", None, "unexpected"])
def test_unknown_account_mode_is_not_displayed_as_demo(mode):
    provider = make_provider({})

    account_mode = provider._account_mode({"trade_mode": mode})
    snapshot = AccountSnapshot(account_mode=account_mode)

    assert snapshot.account_mode.value == "UNKNOWN"


class CloseBrokerStub:
    def __init__(self, positions=(), error=None, result=None):
        self._positions = positions
        self.error = error
        self.result = result

    async def positions(self):
        if self.error is not None:
            raise self.error
        return self._positions

    async def close_position(self, position):
        return self.result


def close_position(ticket=1):
    return Position(ticket=ticket, symbol="EURUSD", side="BUY", volume=0.01, price_open=1.085)


@pytest.mark.asyncio
async def test_close_route_reports_broker_failure_instead_of_not_found(monkeypatch):
    provider = make_provider({}, broker=CloseBrokerStub(error=RuntimeError("MT5 positions unavailable")))
    monkeypatch.setattr(routes, "_provider", provider)

    with pytest.raises(HTTPException) as exc:
        await routes.close_position(1)

    assert exc.value.status_code == 503
    assert exc.value.detail["error_code"] == "BROKER_ERROR"


@pytest.mark.asyncio
async def test_close_all_route_reports_broker_failure(monkeypatch):
    provider = make_provider({}, broker=CloseBrokerStub(error=RuntimeError("MT5 positions unavailable")))
    monkeypatch.setattr(routes, "_provider", provider)

    with pytest.raises(HTTPException) as exc:
        await routes.close_all_positions()

    assert exc.value.status_code == 503
    assert exc.value.detail["error_code"] == "BROKER_ERROR"


@pytest.mark.asyncio
async def test_close_route_reports_reconciliation_required(monkeypatch):
    result = OrderResult(
        ok=False,
        retcode=10012,
        status=OrderStatus.PENDING,
        reconciliation_required=True,
        message="timeout",
    )
    provider = make_provider({}, broker=CloseBrokerStub(positions=[close_position()], result=result))
    monkeypatch.setattr(routes, "_provider", provider)

    with pytest.raises(HTTPException) as exc:
        await routes.close_position(1)

    assert exc.value.status_code == 409
    assert exc.value.detail["error_code"] == "RECONCILIATION_REQUIRED"
    assert exc.value.detail["reconciliation_required"] is True


@pytest.mark.asyncio
async def test_close_route_keeps_not_found_distinct(monkeypatch):
    provider = make_provider({}, broker=CloseBrokerStub(positions=[]))
    monkeypatch.setattr(routes, "_provider", provider)

    with pytest.raises(HTTPException) as exc:
        await routes.close_position(1)

    assert exc.value.status_code == 404


class TrainingBridgeStub:
    def __init__(self):
        self.spec_calls = 0

    async def connect(self):
        return True

    async def account(self):
        return AccountState(
            login=1,
            server="Demo",
            currency="USD",
            trade_mode=TradeMode.DEMO,
            connected=True,
        )

    async def resolve_symbol(self, symbol):
        return "EURUSDm"

    async def spec(self, symbol):
        self.spec_calls += 1
        return EUR

    async def tick(self, symbol):
        return Tick(symbol="EURUSDm", bid=1.085, ask=1.08502, point=EUR.point)

    async def rates(self, symbol, count=300):
        close = [1.085 + index * 0.0001 for index in range(10)]
        return pd.DataFrame(
            {
                "time": pd.date_range("2026-01-01", periods=10, freq="5min", tz="UTC"),
                "open": close,
                "high": [price + 0.001 for price in close],
                "low": [price - 0.001 for price in close],
                "close": close,
                "spread": [15] * 10,
            }
        )

    async def shutdown(self):
        return None


@pytest.mark.asyncio
async def test_train_model_passes_symbol_spec_to_cost_calculation(monkeypatch, tmp_path):
    import scripts.train_model as train_module

    settings = Settings(
        _env_file=None,
        symbols="EURUSD",
        ml_commission_bps=1.0,
        ml_slippage_points=1.0,
        ml_swap_per_lot=1.0,
        ml_model_path=str(tmp_path / "model.pkl"),
        risk_state_path=None,
    )
    bridge = TrainingBridgeStub()
    monkeypatch.setattr(train_module, "get_settings", lambda: settings)
    monkeypatch.setattr(train_module, "ExnessMT5Bridge", lambda *args, **kwargs: bridge)
    monkeypatch.chdir(tmp_path)

    await train_module.train_model()

    report = json.loads((tmp_path / "runtime/ml_evaluation_report.json").read_text(encoding="utf-8"))
    assert bridge.spec_calls == 1
    assert "EURUSD" in report["costs"]
    assert report["costs"]["EURUSD"]["commission_round_trip"] > 0


class ModifyMT5Stub:
    TRADE_ACTION_DEAL = 1
    TRADE_ACTION_SLTP = 3
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    ORDER_TIME_GTC = 0
    ORDER_FILLING_IOC = 1
    ORDER_FILLING_FOK = 2
    ORDER_FILLING_RETURN = 3
    POSITION_TYPE_BUY = 0
    ACCOUNT_TRADE_MODE_DEMO = 0
    ACCOUNT_TRADE_MODE_REAL = 1
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_DONE_PARTIAL = 10010
    TRADE_RETCODE_PLACED = 10008
    TRADE_RETCODE_TIMEOUT = 10012
    TRADE_RETCODE_REQUEUE = 10025
    TRADE_RETCODE_CONNECTION = 10031

    def __init__(self):
        self.order_send_calls = 0
        self.check_result = SimpleNamespace(retcode=0, comment="ok")
        self.order_result = SimpleNamespace(
            retcode=self.TRADE_RETCODE_DONE,
            order=0,
            deal=0,
            volume=0.0,
            price=1.085,
            comment="done",
        )
        self.positions_value = [
            SimpleNamespace(ticket=1, type=self.POSITION_TYPE_BUY, price_open=1.085, volume=0.01)
        ]

    def last_error(self):
        return (-1, "stub error")

    def account_info(self):
        return SimpleNamespace(
            trade_mode=self.ACCOUNT_TRADE_MODE_DEMO,
            server="Demo",
            currency="USD",
            login=123,
            balance=10000.0,
            equity=10000.0,
            margin=0.0,
            margin_free=10000.0,
            profit=0.0,
        )

    def positions_get(self, **kwargs):
        return self.positions_value

    def symbol_info(self, symbol):
        return SimpleNamespace(
            digits=5,
            point=0.00001,
            volume_min=0.01,
            volume_max=50.0,
            volume_step=0.01,
            trade_contract_size=100000.0,
            trade_stops_level=20,
            trade_tick_value=1.0,
            trade_tick_size=0.00001,
            filling_mode=2,
            margin_initial=100.0,
        )

    def symbol_info_tick(self, symbol):
        return SimpleNamespace(bid=1.085, ask=1.08502, time=1767225600)

    def order_check(self, request):
        return self.check_result

    def order_send(self, request):
        self.order_send_calls += 1
        return self.order_result


def modify_bridge():
    bridge = ExnessMT5Bridge(Settings(_env_file=None, risk_state_path=None), dry_run=False)
    stub = ModifyMT5Stub()
    bridge.mt5 = stub
    bridge._resolved["EURUSD"] = "EURUSD"
    return bridge, stub


@pytest.mark.asyncio
async def test_modify_position_requires_successful_order_check():
    bridge, stub = modify_bridge()
    stub.check_result = None

    with pytest.raises(RuntimeError, match="order_check"):
        await bridge.modify_position(1, 1.084, 1.086, "EURUSD")

    assert stub.order_send_calls == 0


@pytest.mark.asyncio
async def test_modify_position_unknown_send_outcome_requires_reconciliation():
    bridge, stub = modify_bridge()
    stub.order_result = None

    with pytest.raises(BrokerOutcomeUnknownError, match="reconcile broker state before retry"):
        await bridge.modify_position(1, 1.084, 1.086, "EURUSD")

    assert stub.order_send_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("retcode", "expected_status"),
    [
        (10010, OrderStatus.PARTIAL),
        (10008, OrderStatus.PENDING),
        (10012, OrderStatus.PENDING),
    ],
)
async def test_modify_position_marks_ambiguous_results_for_reconciliation(retcode, expected_status):
    bridge, stub = modify_bridge()
    stub.order_result.retcode = retcode

    result = await bridge.modify_position(1, 1.084, 1.086, "EURUSD")

    assert result.ok is False
    assert result.status is expected_status
    assert result.reconciliation_required is True
    assert stub.order_send_calls == 1


@pytest.mark.asyncio
async def test_modify_position_done_without_deal_volume_remains_accepted():
    bridge, stub = modify_bridge()

    result = await bridge.modify_position(1, 1.084, 1.086, "EURUSD")

    assert result.ok is True
    assert result.status is OrderStatus.ACCEPTED
    assert result.reconciliation_required is False
