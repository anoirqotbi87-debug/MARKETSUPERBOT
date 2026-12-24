import pandas as pd
import pytest

from src.brokers.mt5_exness.fake import FakeBroker
from src.brokers.mt5_exness.normalize import normalize_volume, sl_tp_prices
from src.core.cent import CentConverter
from src.core.config import Settings
from src.core.models import OrderRequest, OrderStatus, Side, SymbolSpec
from src.data.features import build_features
from src.ml.model import MLModel
from src.risk.manager import RiskManager
from src.strategy.signals import StrategyEngine


EUR = SymbolSpec(symbol="EURUSDc", base_symbol="EURUSD", digits=5, point=0.00001, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100000, stops_level=20, spread_points=15, trade_tick_value=1.0, trade_tick_size=0.00001)
TEST_API_TOKEN = "test-api-token-0123456789abcdef0123456789"


class _StubMT5:
    TRADE_ACTION_DEAL = 1
    ORDER_TYPE_BUY = 0
    ORDER_TIME_GTC = 0
    ORDER_FILLING_IOC = 1
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_DONE_PARTIAL = 10010
    TRADE_RETCODE_PLACED = 10008
    ACCOUNT_TRADE_MODE_DEMO = 0
    ACCOUNT_TRADE_MODE_REAL = 1
    POSITION_TYPE_BUY = 0

    def __init__(self, *, margin=100.0, positions=(), account=True, retcode=10009, fill_volume=0.1):
        from types import SimpleNamespace

        self.margin = margin
        self.positions_value = positions
        self.account_value = SimpleNamespace(
            trade_mode=self.ACCOUNT_TRADE_MODE_DEMO,
            server="Demo",
            currency="USD",
            login=123,
            balance=10000.0,
            equity=10000.0,
            margin=0.0,
            margin_free=10000.0,
            profit=0.0,
        ) if account else None
        self.order_send_calls = 0
        self.margin_args = None
        self.order_result = SimpleNamespace(
            retcode=retcode,
            order=123,
            deal=456,
            volume=fill_volume,
            price=1.10002,
            comment="stub",
        )

    def last_error(self):
        return (-1, "stub error")

    def account_info(self):
        return self.account_value

    def positions_get(self, **kwargs):
        return self.positions_value

    def symbol_info(self, symbol):
        from types import SimpleNamespace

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
        from types import SimpleNamespace

        return SimpleNamespace(bid=1.10000, ask=1.10002, time=1767225600)

    def order_check(self, request):
        from types import SimpleNamespace

        return SimpleNamespace(retcode=0, comment="ok")

    def order_calc_margin(self, order_type, symbol, volume, price):
        self.margin_args = (order_type, symbol, volume, price)
        return self.margin

    def order_send(self, request):
        self.order_send_calls += 1
        return self.order_result


def _stub_mt5_bridge(*, margin=100.0, positions=(), account=True, retcode=10009, fill_volume=0.1):
    from src.brokers.mt5_exness.bridge import ExnessMT5Bridge

    bridge = ExnessMT5Bridge(Settings(_env_file=None), dry_run=False)
    bridge._resolved["EURUSD"] = "EURUSDc"
    stub = _StubMT5(margin=margin, positions=positions, account=account, retcode=retcode, fill_volume=fill_volume)
    bridge.mt5 = stub
    return bridge, stub


def test_cent_usc():
    c = CentConverter("USC")
    assert c.cent_mode and c.scale == 100.0
    assert c.to_standard(15000) == 150.0
    d = c.dual(15000)
    assert d["standard"] == 150.0 and "150.00 USD" in d["label"]


def test_cent_standard():
    c = CentConverter("USD")
    assert not c.cent_mode and c.scale == 1.0


def test_normalize_volume():
    v, st = normalize_volume(0.015, 0.01, 50, 0.01)
    assert v == 0.01 and st == "ok"
    v, st = normalize_volume(0.001, 0.01, 50, 0.01)
    assert st == "below_min"
    v, st = normalize_volume(5, 0.01, 50, 0.01, max_allowed=0.10)
    assert v == 0.10


def test_sl_tp_respects_stops_level():
    sl, tp = sl_tp_prices("BUY", 1.085, 10, 20, EUR)
    assert sl <= 1.085 - 20 * EUR.point + 1e-12


def test_no_lookahead_shift():
    import math
    closes = [100.0 + i * 0.05 + 2.0 * math.sin(i / 3.0) for i in range(50)]
    df = pd.DataFrame({"time": pd.date_range("2026-01-01", periods=50, freq="5min", tz="UTC"), "open": [c - 0.1 for c in closes], "high": [c + 0.3 for c in closes], "low": [c - 0.3 for c in closes], "close": closes, "tick_volume": [100 + (i % 5) * 10 for i in range(50)]})
    f1 = build_features(df)
    df2 = df.copy()
    df2.loc[df2.index[-1], "close"] = 999.0
    f2 = build_features(df2)
    assert f1.iloc[-2]["ret_1"] == f2.iloc[-2]["ret_1"]
    r1, r2 = float(f1.iloc[-2]["rsi_14"]), float(f2.iloc[-2]["rsi_14"])
    assert (r1 != r1 and r2 != r2) or r1 == pytest.approx(r2)


@pytest.fixture
def ohlcv():
    import numpy as np
    rng = np.random.default_rng(7)
    close = 1.085 + np.cumsum(rng.normal(0, 0.0004, 400))
    return pd.DataFrame({"time": pd.date_range("2026-01-01", periods=400, freq="5min", tz="UTC"), "open": close, "high": close + 0.001, "low": close - 0.001, "close": close + rng.normal(0, 0.0002, 400), "tick_volume": rng.integers(100, 900, 400), "spread": 15, "real_volume": 0})


def test_ml_walk_forward(ohlcv):
    m = MLModel()
    metrics = m.train_walk_forward(ohlcv)
    assert "accuracy" in metrics and "auc" in metrics
    assert m.predict_proba_latest(ohlcv) is not None


def test_strategy_signal_shape(ohlcv):
    s = Settings(_env_file=None)
    eng = StrategyEngine(s, None)
    sig = eng.evaluate("EURUSD", ohlcv, type("T", (), {"bid": 1.085, "ask": 1.08515})(), EUR)
    assert 0.0 <= sig.proba <= 1.0


@pytest.mark.asyncio
async def test_risk_rejects_real_without_flags():
    s = Settings(_env_file=None)  # dry, live flags false by default
    rm = RiskManager(s)
    from src.core.models import AccountState, TradeMode
    acct = AccountState(currency="USC", trade_mode=TradeMode.REAL, balance=15000, equity=15000, margin_free=15000, is_cent=True, connected=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    dec = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=100.0)
    assert not dec.allowed and "live_trading_not_allowed" in dec.reasons[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("trade_mode", ["UNKNOWN", "CONTEST"])
async def test_risk_rejects_unknown_account_mode_even_when_live_flags_enabled(trade_mode):
    from src.core.models import AccountState, TradeMode

    settings = Settings(_env_file=None, allow_live_trading=True, allow_real_cent_trading=True)
    risk = RiskManager(settings)
    account = AccountState(
        currency="USD",
        trade_mode=TradeMode.UNKNOWN if trade_mode == "UNKNOWN" else trade_mode,
        balance=10000,
        equity=10000,
        margin_free=10000,
        connected=True,
    )
    request = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)

    decision = await risk.evaluate_order(request, EUR, account, [])

    assert not decision.allowed
    assert decision.reasons == ["account_trade_mode_unknown"]


@pytest.mark.asyncio
async def test_risk_sizing_demo_cent():
    s = Settings(_env_file=None)
    rm = RiskManager(s)
    from src.core.models import AccountState, TradeMode
    acct = AccountState(currency="USC", trade_mode=TradeMode.DEMO, balance=15000, equity=15000, margin_free=15000, is_cent=True, connected=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    dec = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=100.0)
    assert dec.allowed and dec.volume >= EUR.volume_min


@pytest.mark.asyncio
async def test_risk_allows_real_only_when_live_lock_is_explicitly_enabled():
    from src.core.models import AccountState, TradeMode

    settings = Settings(_env_file=None, allow_live_trading=True, allow_real_cent_trading=False)
    risk = RiskManager(settings)
    account = AccountState(
        currency="USD",
        trade_mode=TradeMode.REAL,
        balance=10000,
        equity=10000,
        margin_free=10000,
        connected=True,
    )
    request = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)

    decision = await risk.evaluate_order(request, EUR, account, [], margin_estimate=100)

    assert decision.allowed


@pytest.mark.asyncio
async def test_orchestrator_rejects_disconnected_account_before_order_checks():
    from types import SimpleNamespace

    from src.core.models import AccountState
    from src.main import BotOrchestrator

    class UnavailableAccountBroker:
        def __init__(self):
            self.called_after_account = False

        async def account(self):
            return AccountState(connected=False)

        async def spec(self, symbol):
            self.called_after_account = True
            raise AssertionError("spec must not be queried when account is unavailable")

    orchestrator = BotOrchestrator.__new__(BotOrchestrator)
    broker = UnavailableAccountBroker()
    orchestrator.broker = broker
    orchestrator.state = SimpleNamespace(snapshot=lambda: {"kill_switch": False})
    orchestrator.risk = RiskManager(Settings(_env_file=None))

    with pytest.raises(RuntimeError, match="account data unavailable"):
        await orchestrator.execute(OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.1))

    assert broker.called_after_account is False


@pytest.mark.asyncio
async def test_orchestrator_refresh_state_keeps_disconnected_account_offline():
    from src.core.models import AccountState, TradeMode
    from src.core.state import AppState
    from src.main import BotOrchestrator

    class DisconnectedBroker:
        async def account(self):
            return AccountState(currency="USD", trade_mode=TradeMode.DEMO, connected=False)

        async def positions(self):
            return []

    orchestrator = BotOrchestrator.__new__(BotOrchestrator)
    orchestrator.broker = DisconnectedBroker()
    orchestrator.state = AppState(connected=True)
    orchestrator.risk = RiskManager(Settings(_env_file=None))

    await orchestrator.refresh_state()

    snapshot = orchestrator.state.snapshot()
    assert snapshot["connected"] is False
    assert "account data unavailable" in snapshot["last_error"]


@pytest.mark.asyncio
async def test_orchestrator_does_not_fallback_to_fake_broker_when_mt5_connection_fails():
    from types import SimpleNamespace

    from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
    from src.core.state import AppState
    from src.main import BotOrchestrator

    orchestrator = BotOrchestrator.__new__(BotOrchestrator)
    orchestrator.broker = object.__new__(ExnessMT5Bridge)
    orchestrator.state = AppState()
    orchestrator.agents = []
    orchestrator._tasks = []
    orchestrator._stop = False
    orchestrator.s = SimpleNamespace(symbol_list=[])

    async def connection_unavailable():
        orchestrator._stop = True
        return False

    orchestrator._connect_broker = connection_unavailable

    await orchestrator.run_forever()

    assert isinstance(orchestrator.broker, ExnessMT5Bridge)
    assert orchestrator.state.snapshot()["running"] is False
    assert orchestrator.state.snapshot()["connected"] is False


def _orchestrator_with_broker(broker):
    from types import SimpleNamespace

    from src.main import BotOrchestrator

    orchestrator = BotOrchestrator.__new__(BotOrchestrator)
    orchestrator.broker = broker
    orchestrator.state = SimpleNamespace(
        snapshot=lambda: {"kill_switch": False, "trades_today": 0},
        update=lambda **kw: None,
        incr_trades=lambda n=1: None,
    )
    orchestrator.risk = RiskManager(Settings(_env_file=None))

    async def _publish(topic, payload):
        orchestrator._published = getattr(orchestrator, "_published", [])
        orchestrator._published.append((topic, payload))

    orchestrator.bus = SimpleNamespace(publish=_publish)
    return orchestrator


class MarginProbeBroker:
    """Broker memoire qui trace les volumes passes a calc_margin/open_position."""

    def __init__(self, margins):
        self.margins = list(margins)
        self.margin_volumes = []
        self.open_volumes = []
        self.sent = False

    async def account(self):
        from src.core.models import AccountState, TradeMode

        return AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=100000, equity=100000, margin_free=100000, connected=True)

    async def spec(self, symbol):
        return EUR

    async def tick(self, symbol):
        from src.core.models import Tick

        return Tick(symbol="EURUSDc", bid=1.08500, ask=1.08501, point=0.00001)

    async def positions(self):
        return []

    async def calc_margin(self, req):
        self.margin_volumes.append(req.volume)
        return self.margins.pop(0) if self.margins else req.volume * 100.0

    async def open_position(self, req):
        from src.core.models import OrderResult, OrderStatus

        self.open_volumes.append(req.volume)
        self.sent = True
        return OrderResult(ok=True, status=OrderStatus.FILLED, volume=req.volume, filled_volume=req.volume, requested_volume=req.volume, ticket=1, price=1.08501)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_margin", [None, 0.0, -1.0, float("nan"), float("inf")])
async def test_orchestrator_invalid_margin_returns_failed_result_no_unbound_local(bad_margin):
    from src.core.models import OrderStatus

    broker = MarginProbeBroker(margins=[bad_margin])
    orch = _orchestrator_with_broker(broker)
    result = await orch.execute(OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.1, stop_loss_points=150, take_profit_points=300))
    assert result.ok is False
    assert result.status == OrderStatus.FAILED
    assert result.message == "margin_unavailable"
    assert broker.sent is False and broker.open_volumes == []


@pytest.mark.asyncio
async def test_orchestrator_margin_rechecked_on_final_volume():
    broker = MarginProbeBroker(margins=[])
    orch = _orchestrator_with_broker(broker)
    result = await orch.execute(OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300))
    assert result.ok is True
    assert broker.sent is True
    assert broker.margin_volumes[0] == pytest.approx(0.01)
    assert broker.margin_volumes[-1] == pytest.approx(result.volume) if result.volume else True
    assert len(broker.margin_volumes) == 2


@pytest.mark.asyncio
async def test_orchestrator_rejects_when_final_margin_exceeds_decision():
    from src.core.models import OrderStatus

    broker = MarginProbeBroker(margins=[1.0, 1_000_000.0])
    orch = _orchestrator_with_broker(broker)
    result = await orch.execute(OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300))
    assert result.ok is False
    assert result.status == OrderStatus.FAILED
    assert result.message == "margin_exceeds_risk_decision"
    assert broker.sent is False and broker.open_volumes == []


@pytest.mark.asyncio
async def test_risk_scales_margin_estimate_to_sized_volume():
    from src.core.models import AccountState, TradeMode

    rm = RiskManager(Settings(_env_file=None, max_margin_usage_pct=30.0))
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=100000, equity=100000, margin_free=100000, connected=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300)
    # 0.01 lot -> 4000 margin (4%), sized up to 0.10 lot -> 40000 margin (40% > 30%)
    dec = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=4000.0)
    assert not dec.allowed
    assert dec.estimated_margin == pytest.approx(40000.0)
    assert any("margin_usage_after" in r for r in dec.reasons)


@pytest.mark.asyncio
async def test_fake_broker_e2e():
    b = FakeBroker()
    tick = await b.tick("EURUSD")
    assert tick.ask > tick.bid
    await b.spec("EURUSD")
    r = await b.open_position(OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01))
    assert r.ok and r.ticket
    poss = await b.positions()
    assert len(poss) == 1
    m = await b.modify_position(r.ticket, 1.08, 1.09, "EURUSDc")
    assert m.ok
    c = await b.close_position(poss[0])
    assert c.ok and len(await b.positions()) == 0


@pytest.mark.asyncio
async def test_mt5_positions_none_is_error_but_empty_result_is_flat():
    from src.brokers.mt5_exness.bridge import BrokerDataUnavailableError

    bridge, _ = _stub_mt5_bridge(positions=None)
    with pytest.raises(BrokerDataUnavailableError, match="positions_get unavailable"):
        await bridge.positions()

    bridge, _ = _stub_mt5_bridge(positions=())
    assert await bridge.positions() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("margin", [None, 0.0, float("nan"), float("inf")])
async def test_mt5_unavailable_margin_never_sends_order(margin):
    from src.brokers.mt5_exness.bridge import BrokerDataUnavailableError

    bridge, mt5 = _stub_mt5_bridge(margin=margin)
    request = OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.1,
        stop_loss_points=150,
        take_profit_points=300,
    )

    with pytest.raises(BrokerDataUnavailableError, match="order_calc_margin"):
        await bridge.open_position(request)

    assert mt5.order_send_calls == 0
    assert mt5.margin_args is not None
    assert len(mt5.margin_args) == 4


@pytest.mark.asyncio
async def test_mt5_missing_account_or_positions_never_sends_order():
    from src.brokers.mt5_exness.bridge import BrokerDataUnavailableError

    request = OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.1,
        stop_loss_points=150,
        take_profit_points=300,
    )
    for bridge, mt5 in (
        _stub_mt5_bridge(account=False),
        _stub_mt5_bridge(positions=None),
    ):
        with pytest.raises(BrokerDataUnavailableError):
            await bridge.open_position(request)
        assert mt5.order_send_calls == 0


def test_mt5_request_comment_stays_below_31_characters():
    from types import SimpleNamespace

    bridge, mt5 = _stub_mt5_bridge()

    def order_check(request):
        if len(request["comment"]) >= 31:
            return SimpleNamespace(retcode=1, comment="Invalid comment")
        return SimpleNamespace(retcode=0, comment="ok")

    mt5.order_check = order_check
    req = OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.01,
        stop_loss_points=150,
        take_profit_points=300,
        comment="X" * 40,
    )

    request, _, _ = bridge._build_request_sync(req, "EURUSDc")

    assert request["comment"] == "X" * 30


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("retcode", "fill_volume", "expected_status", "expected_ok", "expected_fill", "needs_reconciliation"),
    [
        (10009, 0.1, OrderStatus.FILLED, True, 0.1, False),
        (10009, 0.0, OrderStatus.ACCEPTED, False, 0.0, True),
        (10010, 0.04, OrderStatus.PARTIAL, False, 0.04, True),
        (10008, 0.1, OrderStatus.PENDING, False, 0.0, True),
        (10030, 0.0, OrderStatus.FAILED, False, 0.0, False),
    ],
)
async def test_mt5_order_retcode_is_not_misreported_as_full_fill(
    retcode, fill_volume, expected_status, expected_ok, expected_fill, needs_reconciliation
):
    bridge, mt5 = _stub_mt5_bridge(retcode=retcode, fill_volume=fill_volume)
    request = OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.1,
        stop_loss_points=150,
        take_profit_points=300,
    )

    result = await bridge.open_position(request)

    assert mt5.order_send_calls == 1
    assert result.ok is expected_ok
    assert result.status is expected_status
    assert result.requested_volume == pytest.approx(0.1)
    assert result.volume == pytest.approx(expected_fill)
    assert result.filled_volume == pytest.approx(expected_fill)
    assert result.reconciliation_required is needs_reconciliation


@pytest.mark.asyncio
async def test_mt5_unknown_order_send_outcome_requires_reconciliation_without_retry():
    from src.brokers.mt5_exness.bridge import BrokerOutcomeUnknownError

    bridge, mt5 = _stub_mt5_bridge()
    mt5.order_result = None
    request = OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.1,
        stop_loss_points=150,
        take_profit_points=300,
    )

    with pytest.raises(BrokerOutcomeUnknownError, match="reconcile broker state before retry"):
        await bridge.open_position(request)

    assert mt5.order_send_calls == 1


@pytest.mark.asyncio
async def test_api_health_and_state(monkeypatch):
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("API_ACCESS_TOKEN", TEST_API_TOKEN)
    from src.core.config import get_settings
    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from src.api.app import app
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200 and h.json()["ok"] is True and h.json()["dry_run"] is True
        assert client.get("/state").status_code == 401
        assert client.get("/api/state").status_code == 401
        st = client.get("/state", headers={"Authorization": f"Bearer {TEST_API_TOKEN}"})
        assert st.status_code == 200
        state = client.get("/api/state", headers={"Authorization": f"Bearer {TEST_API_TOKEN}"}).json()
        assert state["account"]["server"] == "FAKE_BROKER_SIMULATION"
        assert state["account"]["account_mode"] == "DEMO"
        assert state["health"]["mt5_connected"] is False
        assert state["health"]["execution_mode"] == "PAPER"
        page = client.get("/")
        assert page.status_code == 200 and "MARKETSUPERBOT" in page.text


def test_standard_usd_not_cent_despite_suffix_c():
    c = CentConverter("USD", suffix="c")
    assert not c.cent_mode and c.scale == 1.0
    assert c.to_standard(500.0) == 500.0


def test_tick_spread_points():
    from src.core.models import Tick
    t = Tick(symbol="EURUSDc", bid=1.08500, ask=1.08515, point=0.00001)
    assert t.spread_points == 15


def test_settings_safe_defaults(monkeypatch):
    for k in ("ALLOW_LIVE_TRADING", "ALLOW_REAL_CENT_TRADING", "DRY_RUN", "USE_PAPER_BROKER"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=None)
    assert s.allow_live_trading is False
    assert s.allow_real_cent_trading is False
    assert s.dry_run is True
    assert s.use_paper_broker is False


def test_settings_empty_optional_env_vars(monkeypatch):
    for k in ("METALS_STOP_LOSS_POINTS", "METALS_TAKE_PROFIT_POINTS", "CRYPTO_STOP_LOSS_POINTS", "CRYPTO_TAKE_PROFIT_POINTS", "RISK_FIXED_AMOUNT"):
        monkeypatch.setenv(k, "")
    s = Settings(_env_file=None)
    assert s.metals_stop_loss_points is None
    assert s.metals_take_profit_points is None
    assert s.crypto_stop_loss_points is None
    assert s.crypto_take_profit_points is None
    assert s.risk_fixed_amount is None


@pytest.mark.asyncio
async def test_risk_kill_drawdown_spread_and_real_cent_caps():
    s = Settings(_env_file=None)
    s.allow_live_trading = True
    s.allow_real_cent_trading = True
    from src.core.models import AccountState, Position, TradeMode
    rm = RiskManager(s)
    acct = AccountState(currency="USC", trade_mode=TradeMode.REAL, balance=15000, equity=15000, margin_free=15000, is_cent=True, connected=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    rm.activate_kill()
    dec = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=100.0)
    assert not dec.allowed and dec.reasons[0] == "kill_switch_active"
    rm.deactivate_kill()
    dec = await rm.evaluate_order(req, EUR, acct, [], spread_points=9999)
    assert not dec.allowed and "max_spread" in dec.reasons[0]
    rm.update_day(acct)
    acct.equity = 14000
    dec = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=100.0)
    assert not dec.allowed and "max_daily_loss" in dec.reasons[0]
    acct.equity = 15000
    dec = await rm.evaluate_order(req, EUR, acct, [], trades_today=s.real_cent_max_trades)
    assert not dec.allowed and dec.reasons[0] == "real_cent_max_trades"
    dec = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=100.0)
    assert dec.allowed and dec.volume <= s.real_cent_max_lot + 1e-12
    pos = Position(ticket=1, symbol="EURUSDc", side="BUY", volume=0.01, price_open=1.085, sl=1.083, tp=1.087)
    bad = rm.evaluate_levels_modify(pos, 1.09, 1.088, EUR, acct)
    assert not bad.allowed
    good = rm.evaluate_levels_modify(pos, 1.084, 1.088, EUR, acct)
    assert good.allowed
    impact = rm.impact_estimate(pos, 1.084, 1.088, EUR, cent_scale=100.0)
    assert impact["estimated_loss_standard"] == impact["estimated_loss_raw"] / 100.0


@pytest.mark.asyncio
async def test_api_modify_levels_mock_ok_and_rollback(monkeypatch):
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    monkeypatch.setenv("API_ACCESS_TOKEN", TEST_API_TOKEN)
    from src.core.config import get_settings
    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from src.api.app import app
    with TestClient(app) as client:
        bad = client.post("/api/positions/987654321/levels", json={
            "ticket": 987654321, "request_id": "t-bad", "symbol": "EURUSDc",
            "sl": 1.0900, "tp": 1.0870, "source": "CHART_DRAG",
            "client_timestamp": "2026-12-13T00:00:00Z", "expected_version": 0,
        }, headers={"Authorization": f"Bearer {TEST_API_TOKEN}"})
        assert bad.status_code == 200
        assert bad.json()["ok"] is False
        assert bad.json()["rollback_to"]["sl"] == 1.083
        ok = client.post("/api/positions/987654321/levels", json={
            "ticket": 987654321, "request_id": "t-ok", "symbol": "EURUSDc",
            "sl": 1.0840, "tp": 1.0880, "source": "CHART_DRAG",
            "client_timestamp": "2026-12-13T00:00:00Z", "expected_version": 0,
        }, headers={"Authorization": f"Bearer {TEST_API_TOKEN}"})
        assert ok.status_code == 200 and ok.json()["ok"] is True
        assert ok.json()["impact"] is not None


def test_api_mutations_require_token(monkeypatch):
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    monkeypatch.setenv("API_ACCESS_TOKEN", TEST_API_TOKEN)
    from src.core.config import get_settings
    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from src.api.app import app

    with TestClient(app) as client:
        assert client.post("/api/control/pause").status_code == 401
        assert client.post("/api/control/pause", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.post("/api/control/pause", headers={"Authorization": f"Bearer {TEST_API_TOKEN}"}).status_code == 200
        assert client.get("/api/config").status_code == 401
        assert client.get("/api/config", headers={"Authorization": f"Bearer {TEST_API_TOKEN}"}).status_code == 200


def test_api_fails_closed_without_configured_token(monkeypatch):
    from starlette.websockets import WebSocketDisconnect

    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    from src.core.config import get_settings
    from fastapi.testclient import TestClient
    from src.api.app import app

    monkeypatch.setenv("API_ACCESS_TOKEN", "too-short")
    get_settings.cache_clear()
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.post("/api/control/pause", headers={"Authorization": f"Bearer {TEST_API_TOKEN}"}).status_code == 503
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/telemetry") as ws:
                ws.receive_json()
    monkeypatch.setenv("API_ACCESS_TOKEN", "")
    get_settings.cache_clear()
    with TestClient(app) as client:
        assert client.post("/api/control/pause", headers={"Authorization": f"Bearer {TEST_API_TOKEN}"}).status_code == 503


def test_websocket_telemetry_requires_token(monkeypatch):
    from starlette.websockets import WebSocketDisconnect

    monkeypatch.setenv("API_ACCESS_TOKEN", TEST_API_TOKEN)
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    from src.core.config import get_settings
    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from src.api.app import app

    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/telemetry") as ws:
                ws.receive_json()
        with client.websocket_connect("/ws/telemetry") as ws:
            ws.send_json({"type": "auth", "token": "wrong"})
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
        with client.websocket_connect("/ws/telemetry") as ws:
            ws.send_json({"type": "auth", "token": TEST_API_TOKEN})
            assert ws.receive_json()["topic"] == "init"


@pytest.mark.asyncio
async def test_reproducible_paper_broker_records_fill_pnl_and_reject(tmp_path):
    from src.brokers.paper import ReproduciblePaperBroker
    from src.core.models import TradeMode

    ticks = [
        {"timestamp": 1767225600, "symbol": "EURUSD", "mid": 1.0850, "spread_points": 15},
        {"timestamp": 1767225900, "symbol": "EURUSD", "mid": 1.0830, "spread_points": 15},
    ]
    broker = ReproduciblePaperBroker(
        initial_balance=10000,
        ticks=ticks,
        commission_bps=1,
        slippage_points=1,
        record_path=str(tmp_path / "paper.jsonl"),
    )
    first = await broker.tick("EURUSD")
    assert first.time == 1767225600
    result = await broker.open_position(OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.10,
        stop_loss_points=150,
        take_profit_points=300,
        planned_risk_amount=50,
        planned_stop_loss=15,
    ))
    assert result.ok and result.dry_run
    assert broker.positions_list[0].profit < 0
    second = await broker.tick("EURUSD")
    assert second.time == 1767225900
    assert not broker.positions_list
    assert broker.realized_pnl != 0
    reject = await broker.open_position(OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.001))
    assert not reject.ok
    records = (tmp_path / "paper.jsonl").read_text(encoding="utf-8").splitlines()
    events = [__import__("json").loads(line)["event"] for line in records]
    assert "open" in events and "close" in events and "reject" in events and "trigger" in events
    close_record = next(__import__("json").loads(line) for line in records if __import__("json").loads(line)["event"] == "close")
    assert close_record["reason"] == "stop_loss_gap"
    assert close_record["actual_loss_to_planned_stop_ratio"] > 1
    assert close_record["data_source"] == "provided_ticks"
    account = await broker.account()
    assert account.trade_mode == TradeMode.DEMO and account.connected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("side", "final_mid", "expected_reason"),
    [
        (Side.BUY, 1.09900, "stop_loss"),
        (Side.BUY, 1.09800, "stop_loss_gap"),
        (Side.SELL, 1.10100, "stop_loss"),
        (Side.SELL, 1.10200, "stop_loss_gap"),
    ],
)
async def test_paper_broker_distinguishes_stop_loss_from_gap(tmp_path, side, final_mid, expected_reason):
    import json

    from src.brokers.paper import ReproduciblePaperBroker

    ticks = [
        {"timestamp": 1767225600, "symbol": "EURUSD", "mid": 1.10000, "spread_points": 0},
        {"timestamp": 1767225900, "symbol": "EURUSD", "mid": final_mid, "spread_points": 0},
    ]
    broker = ReproduciblePaperBroker(
        initial_balance=10000,
        ticks=ticks,
        commission_bps=0,
        slippage_points=0,
        record_path=str(tmp_path / "paper.jsonl"),
    )
    await broker.tick("EURUSD")
    result = await broker.open_position(OrderRequest(
        symbol="EURUSD",
        side=side,
        volume=0.01,
        stop_loss_points=100,
        take_profit_points=200,
    ))
    assert result.ok

    await broker.tick("EURUSD")

    assert not broker.positions_list
    records = [json.loads(line) for line in (tmp_path / "paper.jsonl").read_text(encoding="utf-8").splitlines()]
    trigger = next(record for record in records if record["event"] == "trigger")
    close = next(record for record in records if record["event"] == "close")
    assert trigger["reason"] == expected_reason
    assert close["reason"] == expected_reason


def test_model_load_requires_trusted_sha256(tmp_path):
    import hashlib

    from src.ml.model import MLModel

    model_path = tmp_path / "model.pkl"
    model = MLModel()
    model.save(str(model_path))
    expected = hashlib.sha256(model_path.read_bytes()).hexdigest()
    assert model.load(str(model_path)) is False
    assert model.load(str(model_path), expected_sha256="0" * 64) is False
    assert model.load(str(model_path), expected_sha256=expected) is True
    model_path.write_bytes(model_path.read_bytes() + b"tampered")
    assert model.load(str(model_path), expected_sha256=expected) is False
    model_path.with_name(model_path.name + ".sha256").unlink()
    assert model.load(str(model_path), expected_sha256=expected) is False


def test_paper_broker_loads_timestamped_csv(tmp_path):
    from src.brokers.paper import ReproduciblePaperBroker

    csv_path = tmp_path / "ticks.csv"
    csv_path.write_text(
        "timestamp,symbol,mid,spread_points\n"
        "2026-01-01T00:00:00Z,EURUSD,1.085,15\n"
        "2026-01-01T00:05:00Z,EURUSD,1.086,18\n",
        encoding="utf-8",
    )
    ticks = ReproduciblePaperBroker.load_ticks_csv(str(csv_path))
    assert ticks[0]["timestamp"] == 1767225600
    assert ticks[1]["spread_points"] == 18

    bad_csv = tmp_path / "unordered.csv"
    bad_csv.write_text(
        "timestamp,symbol,mid\n"
        "2026-01-01T00:05:00Z,EURUSD,1.085\n"
        "2026-01-01T00:00:00Z,EURUSD,1.086\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="chronological"):
        ReproduciblePaperBroker.load_ticks_csv(str(bad_csv))


@pytest.mark.asyncio
async def test_paper_broker_defaults_missing_spread_points(tmp_path):
    from src.brokers.paper import ReproduciblePaperBroker

    csv_path = tmp_path / "ticks.csv"
    csv_path.write_text(
        "timestamp,symbol,mid\n"
        "2026-01-01T00:00:00Z,EURUSD,1.085\n"
        "2026-01-01T00:05:00Z,EURUSD,1.086\n",
        encoding="utf-8",
    )
    broker = ReproduciblePaperBroker(
        ticks_csv_path=str(csv_path),
        record_path=str(tmp_path / "paper.jsonl"),
    )

    tick = await broker.tick("EURUSD")
    assert tick.spread_points == 15

    rates = await broker.rates("EURUSD")
    assert rates.iloc[0]["spread"] == 15

    opened = await broker.open_position(OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01))
    assert opened.ok
    closed = await broker.close_position(broker.positions_list[0])
    assert closed.ok


@pytest.mark.asyncio
async def test_paper_broker_preserves_zero_spread_points(tmp_path):
    from src.brokers.paper import ReproduciblePaperBroker

    broker = ReproduciblePaperBroker(
        ticks=[{"timestamp": 1767225600, "symbol": "EURUSD", "mid": 1.085, "spread_points": 0}],
        record_path=str(tmp_path / "zero-spread.jsonl"),
    )

    tick = await broker.tick("EURUSD")

    assert tick.spread_points == 0


@pytest.mark.asyncio
async def test_historical_replay_without_spread_column(tmp_path):
    from src.brokers.replay import run_replay

    market_csv = tmp_path / "market.csv"
    market_csv.write_text(
        "timestamp,symbol,mid,signal\n"
        "2026-01-01T00:00:00Z,EURUSD,1.085,BUY\n"
        "2026-01-01T00:05:00Z,EURUSD,1.086,\n",
        encoding="utf-8",
    )

    report = await run_replay(market_csv, tmp_path / "trades.jsonl")

    assert report["performance"]["opening_fills"] == 1
    assert report["performance"]["closed_trades"] == 1


@pytest.mark.asyncio
async def test_historical_replay_multisymbol_reports_costs_drawdown_and_exposure(tmp_path):
    import csv
    import json

    from src.brokers.replay import run_replay

    market_csv = tmp_path / "market.csv"
    with market_csv.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "timestamp", "symbol", "open", "high", "low", "close",
                "spread_points", "signal", "volume", "stop_loss_points", "take_profit_points",
            ],
        )
        writer.writeheader()
        writer.writerow({
            "timestamp": "2026-01-01T00:00:00Z", "symbol": "EURUSD",
            "open": 1.085, "high": 1.086, "low": 1.082, "close": 1.084,
            "spread_points": 15, "signal": "BUY", "volume": 0.1,
            "stop_loss_points": 150, "take_profit_points": 300,
        })
        writer.writerow({
            "timestamp": "2026-01-01T00:00:00Z", "symbol": "XAUUSD",
            "open": 2000, "high": 2002, "low": 1998, "close": 2001,
            "spread_points": 25, "signal": "SELL", "volume": 0.1,
            "stop_loss_points": 150, "take_profit_points": 300,
        })

    journal = tmp_path / "trades.jsonl"
    report = await run_replay(
        market_csv,
        journal,
        initial_balance=10000,
        commission_bps=1,
        slippage_points=1,
        source_name="local deterministic two-symbol OHLC fixture",
    )
    performance = report["performance"]
    assert report["data"]["symbols"] == ["EURUSD", "XAUUSD"]
    assert report["data"]["events"] == 8
    assert performance["opening_fills"] == 2
    assert performance["closed_trades"] == 2
    assert performance["rejected_orders"] == 0
    assert performance["commission_paid"] > 0
    assert performance["net_pnl"] < 0
    assert performance["net_pnl"] == pytest.approx(performance["realized_net_pnl"])
    assert performance["max_drawdown"] > 0
    assert performance["max_drawdown_pct"] > 0
    assert performance["max_gross_exposure"] > 20000
    assert performance["max_realized_loss_to_planned_stop_ratio"] > 1
    assert report["assumptions"]["financing_or_swap_included"] is False
    events = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
    assert {event["symbol"] for event in events if event["event"] == "open"} == {"EURUSD", "XAUUSD"}
    assert all(event["data_source"] == "csv_replay" for event in events)

    with pytest.raises(FileExistsError, match="Refusing to append"):
        await run_replay(market_csv, journal)


def test_historical_replay_rejects_inconsistent_ohlc(tmp_path):
    from src.brokers.replay import load_replay_csv

    market_csv = tmp_path / "bad.csv"
    market_csv.write_text(
        "timestamp,symbol,open,high,low,close\n"
        "2026-01-01T00:00:00Z,EURUSD,1.08,1.07,1.09,1.085\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="OHLC"):
        load_replay_csv(market_csv)


@pytest.mark.asyncio
@pytest.mark.parametrize("option", ["slippage_points", "default_spread_points"])
@pytest.mark.parametrize("value", [float("nan"), float("inf")])
async def test_replay_rejects_non_finite_execution_options(tmp_path, option, value):
    from src.brokers.replay import run_replay

    market_csv = tmp_path / "market.csv"
    market_csv.write_text(
        "timestamp,symbol,mid\n"
        "2026-01-01T00:00:00Z,EURUSD,1.085\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Replay numeric options must be finite"):
        await run_replay(market_csv, tmp_path / "trades.jsonl", **{option: value})


def test_historical_replay_loads_timestamped_ticks_and_rejects_bad_signal_values(tmp_path):
    from src.brokers.replay import load_replay_csv

    ticks_csv = tmp_path / "ticks.csv"
    ticks_csv.write_text(
        "timestamp,symbol,mid,spread_points,signal,volume\n"
        "2026-01-01T00:00:00Z,EURUSD,1.085,15,BUY,0.01\n"
        "2026-01-01T00:00:01Z,XAUUSD,2000,25,,\n",
        encoding="utf-8",
    )
    events = load_replay_csv(ticks_csv)
    assert [(event["symbol"], event["mid"]) for event in events] == [("EURUSD", 1.085), ("XAUUSD", 2000)]
    assert events[0]["signal"] == "BUY" and events[0]["volume"] == 0.01
    assert events[1].get("signal") is None

    invalid_csv = tmp_path / "invalid-signal.csv"
    invalid_csv.write_text(
        "timestamp,symbol,mid,signal\n"
        "2026-01-01T00:00:00Z,EURUSD,1.085,SHORT\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid replay CSV row"):
        load_replay_csv(invalid_csv)


@pytest.mark.asyncio
async def test_paper_broker_replays_symbols_independently(tmp_path):
    from src.brokers.paper import ReproduciblePaperBroker

    broker = ReproduciblePaperBroker(
        ticks=[
            {"timestamp": 1767225600, "symbol": "EURUSD", "mid": 1.0850},
            {"timestamp": 1767225600, "symbol": "XAUUSD", "mid": 2000.0},
            {"timestamp": 1767225600, "symbol": "GBPUSD", "mid": 1.2700},
            {"timestamp": 1767225900, "symbol": "EURUSD", "mid": 1.0860},
            {"timestamp": 1767225900, "symbol": "XAUUSD", "mid": 2001.0},
            {"timestamp": 1767225900, "symbol": "GBPUSD", "mid": 1.2710},
        ],
        record_path=str(tmp_path / "multi-symbol.jsonl"),
    )
    eur_first = await broker.tick("EURUSD")
    gold_first = await broker.tick("XAUUSD")
    gbp_first = await broker.tick("GBPUSD")
    eur_second = await broker.tick("EURUSD")
    gold_second = await broker.tick("XAUUSD")
    gbp_second = await broker.tick("GBPUSD")

    assert eur_first.ask == pytest.approx(1.0850 + 15 * 0.00001 / 2)
    assert eur_second.ask == pytest.approx(1.0860 + 15 * 0.00001 / 2)
    assert gold_first.ask == pytest.approx(2000.0 + 25 * 0.01 / 2)
    assert gold_second.ask == pytest.approx(2001.0 + 25 * 0.01 / 2)
    assert gbp_first.ask == pytest.approx(1.2700 + 15 * 0.00001 / 2)
    assert gbp_second.ask == pytest.approx(1.2710 + 15 * 0.00001 / 2)
    with pytest.raises(ValueError, match="No paper ticks"):
        await broker.tick("BTCUSD")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("symbol", "start", "end", "expected_pnl"),
    [("BTCUSD", 100.0, 101.0, 0.01), ("XAUUSD", 2000.0, 2001.0, 1.0)],
)
async def test_paper_broker_pnl_matches_contract_size(tmp_path, symbol, start, end, expected_pnl):
    from src.brokers.paper import ReproduciblePaperBroker

    broker = ReproduciblePaperBroker(
        ticks=[
            {"timestamp": 1767225600, "symbol": symbol, "mid": start, "spread_points": 0},
            {"timestamp": 1767225900, "symbol": symbol, "mid": end, "spread_points": 0},
        ],
        commission_bps=0,
        slippage_points=0,
        record_path=str(tmp_path / f"{symbol}.jsonl"),
    )
    await broker.tick(symbol)
    opened = await broker.open_position(OrderRequest(symbol=symbol, side=Side.BUY, volume=0.01))
    assert opened.ok
    await broker.tick(symbol)
    position = broker.positions_list[0]
    assert position.profit == pytest.approx(expected_pnl)
    await broker.close_position(position)
    assert broker.deals[-1]["gross_pnl"] == pytest.approx(expected_pnl)


def test_paper_health_does_not_claim_mt5_connection(tmp_path):
    from types import SimpleNamespace

    from src.api.routes import RealTelemetryProvider
    from src.brokers.paper import ReproduciblePaperBroker

    broker = ReproduciblePaperBroker(
        ticks=[{"timestamp": 1767225600, "symbol": "EURUSD", "mid": 1.0850}],
        record_path=str(tmp_path / "health.jsonl"),
    )
    orchestrator = SimpleNamespace(
        broker=broker,
        state=SimpleNamespace(snapshot=lambda: {"connected": True, "running": True}),
        risk=SimpleNamespace(kill_switch=False),
    )
    provider = RealTelemetryProvider(orchestrator, SimpleNamespace(exness_symbol_suffix="c"))
    health = provider.get_system_health()

    assert health.execution_mode.value == "PAPER"
    assert health.mt5_connected is False
    assert health.bot_state.value == "RUNNING"


@pytest.mark.asyncio
async def test_mock_provider_account_amounts_follow_declared_cent_scale(monkeypatch):
    import src.api.provider as provider_module

    provider = provider_module.MockExnessCentStream()
    provider._running = True
    sleep_calls = 0

    async def stop_after_one_update(_delay):
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls > 1:
            provider._running = False

    monkeypatch.setattr(provider_module.asyncio, "sleep", stop_after_one_update)
    await provider._position_loop()

    scale = provider._account.cent_scale
    total_pnl = sum(position.profit_raw for position in provider._positions)
    assert provider._account.equity_raw == pytest.approx(provider._account.balance_raw + total_pnl)
    assert provider._account.equity_standard == pytest.approx(provider._account.equity_raw / scale)
    assert provider._account.floating_pnl_standard == pytest.approx(total_pnl / scale)
    assert all(position.profit_standard == pytest.approx(position.profit_raw / scale) for position in provider._positions)

    ticket = provider._positions[0].ticket
    assert await provider.close_position(ticket)
    assert provider._account.balance_standard == pytest.approx(provider._account.balance_raw / scale)


def test_conservative_risk_stress_includes_gap_and_costs():
    s = Settings(_env_file=None)
    rm = RiskManager(s)
    stress = rm.conservative_execution_stress(
        risk_amount=50,
        sl_points=150,
        spread_points=20,
        gap_points=40,
        commission_per_lot=3,
        volume=0.2,
        point_value_per_lot=1,
    )
    assert stress["stressed_stop_points"] == 210
    assert stress["estimated_extra_cost"] == 12.6
    assert stress["stressed_loss_estimate"] == 42.6
    assert stress["budget_exceeded"] is False


def test_asset_class_classification_and_calibration():
    from src.core.asset_class import AssetClass, calibrated_points, classify_symbol

    assert classify_symbol("EURUSD") is AssetClass.FOREX
    assert classify_symbol("EURUSDm") is AssetClass.FOREX
    assert classify_symbol("GBPJPYc") is AssetClass.FOREX
    assert classify_symbol("XAUUSD") is AssetClass.METALS
    assert classify_symbol("XAUUSDm") is AssetClass.METALS
    assert classify_symbol("XAGUSD") is AssetClass.METALS
    assert classify_symbol("BTCUSD") is AssetClass.CRYPTO
    assert classify_symbol("BTCUSDm") is AssetClass.CRYPTO
    assert classify_symbol("ETHUSD") is AssetClass.CRYPTO
    assert classify_symbol("US30") is AssetClass.OTHER
    assert calibrated_points("EURUSD", 150, 300) == (150.0, 300.0)
    assert calibrated_points("XAUUSD", 150, 300) == (500.0, 1000.0)
    assert calibrated_points("BTCUSD", 150, 300) == (15000.0, 30000.0)
    assert calibrated_points("BTCUSD", 200, 400) == (20000.0, 40000.0)
    assert calibrated_points("XAUUSD", 200, 400) == (667.0, 1333.0)
    assert calibrated_points("BTCUSD", 150, 300, crypto_sl=9000, crypto_tp=18000) == (9000.0, 18000.0)
    assert calibrated_points("US30", 150, 300) == (150.0, 300.0)
    from src.core.sl_tp import resolve_sl_tp_points

    assert resolve_sl_tp_points("BTCUSD", 9000, 18000) == (9000.0, 18000.0)
    assert resolve_sl_tp_points("BTCUSD", None, None) == (15000.0, 30000.0)
    assert resolve_sl_tp_points("EURUSD", None, None) == (150.0, 300.0)


def test_settings_points_for_symbol_and_legacy_payload_compat():
    from src.api.schemas import BotConfigPayload

    s = Settings(_env_file=None)
    assert s.points_for_symbol("EURUSD") == (150.0, 300.0)
    assert s.points_for_symbol("XAUUSD") == (500.0, 1000.0)
    assert s.points_for_symbol("BTCUSD") == (15000.0, 30000.0)
    s.crypto_stop_loss_points = 9000
    assert s.points_for_symbol("BTCUSD") == (9000.0, 30000.0)
    legacy = BotConfigPayload.model_validate({"stop_loss_points": 150, "take_profit_points": 300})
    assert legacy.metals_stop_loss_points is None
    assert legacy.crypto_take_profit_points is None
    assert legacy.calibration is None


@pytest.mark.asyncio
async def test_risk_rejects_sl_tp_below_stops_level():
    from src.core.models import AccountState, TradeMode

    s = Settings(_env_file=None)
    s.allow_live_trading = True
    s.allow_real_cent_trading = True
    rm = RiskManager(s)
    acct = AccountState(currency="USC", trade_mode=TradeMode.REAL, balance=15000, equity=15000, margin_free=15000, is_cent=True, connected=True)
    btc = SymbolSpec(symbol="BTCUSDm", base_symbol="BTCUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=1.0, stops_level=20000, spread_points=10, trade_tick_value=0.01, trade_tick_size=0.01)
    legacy_req = OrderRequest(symbol="BTCUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300)
    dec = await rm.evaluate_order(legacy_req, btc, acct, [])
    assert not dec.allowed and dec.reasons[0] == "sl_too_close_stops_level"
    sl_pts, tp_pts = s.points_for_symbol("BTCUSD")
    assert sl_pts == 15000.0 and tp_pts == 30000.0
    calibrated_req = OrderRequest(symbol="BTCUSD", side=Side.BUY, volume=0.01, stop_loss_points=sl_pts, take_profit_points=tp_pts)
    dec2 = await rm.evaluate_order(calibrated_req, btc, acct, [])
    assert not dec2.allowed and dec2.reasons[0] == "sl_too_close_stops_level"
    btc2 = SymbolSpec(symbol="BTCUSDm", base_symbol="BTCUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=1.0, stops_level=10000, spread_points=10, trade_tick_value=0.01, trade_tick_size=0.01)
    dec3 = await rm.evaluate_order(calibrated_req, btc2, acct, [], margin_estimate=100.0)
    assert dec3.allowed


def test_apply_runtime_config_does_not_override_locks(tmp_path, monkeypatch):
    import json as _json

    from src.api.app import _apply_runtime_config

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "runtime_config.json").write_text(
        _json.dumps({"allow_live_trading": True, "allow_real_cent_trading": True, "dry_run": True}),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    s = Settings(_env_file=None)
    before_dry = s.dry_run
    _apply_runtime_config(s)
    assert s.allow_live_trading is False
    assert s.allow_real_cent_trading is False
    assert s.dry_run == before_dry


def test_features_stationary_scale_invariant(ohlcv):
    from src.data.features import FEATURES, build_features

    assert "ema_fast" not in FEATURES and "ema_slow" not in FEATURES
    assert "atr_14" not in FEATURES and "macd_hist" not in FEATURES
    scaled = ohlcv.copy()
    for col in ("open", "high", "low", "close"):
        scaled[col] = scaled[col] * 1000.0
    f1 = build_features(ohlcv)[FEATURES].dropna()
    f2 = build_features(scaled)[FEATURES].dropna()
    assert len(f1) == len(f2) and len(f1) > 100
    assert bool((abs(f1.to_numpy() - f2.to_numpy()) < 1e-9).all())


def test_triple_barrier_labels_net_of_cost():
    import numpy as np

    from src.data.features import build_features
    from src.ml.labels import triple_barrier_labels

    n = 120
    close = 100.0 + np.cumsum(np.full(n, 0.3))
    df = pd.DataFrame({"open": close - 0.05, "high": close + 0.1, "low": close - 0.1, "close": close, "tick_volume": 100})
    f = build_features(df)
    lab = triple_barrier_labels(f, horizon=12, atr_mult=1.0, cost=0.05)
    valid = lab["label"].dropna()
    assert len(valid) > 50
    assert float(valid.iloc[:40].mean()) > 0.8
    lab_costly = triple_barrier_labels(f, horizon=12, atr_mult=1.0, cost=1e9)
    assert bool(lab_costly["label"].isna().all())


@pytest.mark.parametrize(("column", "row", "label_row"), [("close", 1, 1), ("high", 2, 1), ("low", 2, 1)])
def test_triple_barrier_labels_rejects_non_finite_prices(column, row, label_row):
    import numpy as np

    from src.ml.labels import triple_barrier_labels

    close = np.full(6, 100.0)
    df = pd.DataFrame({
        "open": close,
        "high": close + 1.0,
        "low": close - 1.0,
        "close": close,
        "atr_14": np.ones(6),
    })
    df.loc[row, column] = np.nan

    lab = triple_barrier_labels(df, horizon=1, atr_mult=1.0)

    assert pd.isna(lab.loc[label_row, "label"])


def test_purged_folds_embargo():
    from src.ml.evaluation import purged_expanding_folds

    folds = purged_expanding_folds(1000, horizon=12, n_folds=5)
    assert len(folds) == 5
    for train_end, test_start, test_end in folds:
        assert train_end == test_start - 12
        assert train_end >= 50
        assert test_end > test_start
    assert folds[0][1] == 500
    assert folds[-1][2] == 1000


def test_evaluate_models_uses_original_rows_for_filtered_folds():
    import numpy as np

    from src.ml.evaluation import evaluate_models

    row_ids = np.arange(0, 120, 2)
    rows = len(row_ids)
    models = []

    class RecordingModel:
        classes_ = np.array([0, 1])

        def fit(self, X, y):
            self.train_rows = X[:, 0].astype(int).tolist()
            return self

        def predict_proba(self, X):
            self.test_rows = X[:, 0].astype(int).tolist()
            return np.column_stack([np.full(len(X), 0.5), np.full(len(X), 0.5)])

    def maker():
        model = RecordingModel()
        models.append(model)
        return model

    ds = {
        "symbol": "EURUSD",
        "X": row_ids.reshape(-1, 1).astype(float),
        "y": np.arange(rows) % 2,
        "move_atr": np.ones(rows),
        "cost_atr": np.zeros(rows),
        "row_ids": row_ids,
        "n_rows": 120,
    }

    result = evaluate_models([ds], {"recording": maker}, horizon=10, n_folds=1)

    folds = result["recording"]["folds"]["EURUSD"]
    assert len(folds) == 1
    assert folds[0]["train_end"] == 50
    assert folds[0]["test_start"] == 60
    assert models[0].train_rows == row_ids[row_ids < 50].tolist()
    assert models[0].test_rows == row_ids[row_ids >= 60].tolist()


def test_calibrated_lightgbm_rejects_insufficient_embargo(monkeypatch):
    import numpy as np

    from src.ml.evaluation import CalibratedLightGBM

    class FakeBase:
        classes_ = np.array([0, 1])

        def fit(self, X, y):
            return self

        def predict_proba(self, X):
            p = np.full(len(X), 0.5)
            return np.column_stack([1.0 - p, p])

    model = CalibratedLightGBM(horizon=12)
    monkeypatch.setattr(model, "_make_base", lambda: FakeBase())

    with pytest.raises(ValueError, match="embargo"):
        model.fit(np.zeros((20, 2)), np.arange(20) % 2)


def test_calibrated_lightgbm_keeps_calibration_out_of_base_fit(monkeypatch):
    import numpy as np

    from src.ml.evaluation import CalibratedLightGBM

    bases = []

    class FakeBase:
        classes_ = np.array([0, 1])

        def fit(self, X, y):
            self.fit_rows = X[:, 0].astype(int).tolist()
            return self

        def predict_proba(self, X):
            p = np.full(len(X), 0.5)
            return np.column_stack([1.0 - p, p])

    class FakeCalibrator:
        def __init__(self, *args, **kwargs):
            pass

        def fit(self, z, y):
            self.y = y
            return self

    def make_base():
        base = FakeBase()
        bases.append(base)
        return base

    model = CalibratedLightGBM(horizon=2)
    monkeypatch.setattr(model, "_make_base", make_base)
    monkeypatch.setattr("src.ml.evaluation.LogisticRegression", FakeCalibrator)
    X = np.column_stack([np.arange(40), np.arange(40)])
    y = np.arange(40) % 2

    model.fit(X, y)

    assert all(row < 30 for base in bases for row in base.fit_rows)
    assert model.calibrator_.y.tolist() == y[30:].tolist()


def test_compute_metrics_selective_net_expectancy():
    import numpy as np

    from src.ml.evaluation import compute_metrics

    y = np.array([1, 1, 0, 0, 1, 0])
    p = np.array([0.9, 0.8, 0.1, 0.2, 0.4, 0.6])
    move = np.array([1.0, 1.0, -1.0, -1.0, 0.5, -0.5])
    cost = np.array([0.1] * 6)
    m = compute_metrics(y, p, move, cost, threshold=0.62)
    assert m["selective_n"] == 4
    assert m["selective_accuracy"] == pytest.approx(1.0)
    assert m["selective_net_expectancy_atr"] == pytest.approx(0.9)


def test_model_dimension_guard_returns_neutral(ohlcv):
    import numpy as np

    from src.data.features import FEATURES
    from src.ml.model import MLModel, NumpyLogisticClassifier

    m = MLModel()
    base = NumpyLogisticClassifier()
    base.fit(np.zeros((20, 3)), np.array([0, 1] * 10))
    m.model = base
    m.features = list(FEATURES[:2])
    m.trained = True
    assert m.predict_proba_latest(ohlcv) == 0.5


class _FakeML:
    def __init__(self, proba):
        self._proba = proba

    def predict_proba_latest(self, df):
        return self._proba


def _noisy_up_df():
    import numpy as np

    rng = np.random.default_rng(3)
    close = 1.085 + np.cumsum(rng.normal(0.001, 0.0008, 200))
    return pd.DataFrame({"time": pd.date_range("2026-01-01", periods=200, freq="5min", tz="UTC"), "open": close, "high": close + 0.001, "low": close - 0.001, "close": close, "tick_volume": 100})


def test_signal_threshold_below_half_is_clamped_neutral_at_half(ohlcv):
    s = Settings(_env_file=None, ml_threshold=0.3)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = StrategyEngine(s, _FakeML(0.5)).evaluate("EURUSD", _noisy_up_df(), tick, EUR)
    assert sig.side is None


def test_signal_nan_proba_sanitized_to_neutral(ohlcv):
    s = Settings(_env_file=None)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = StrategyEngine(s, _FakeML(float("nan"))).evaluate("EURUSD", _noisy_up_df(), tick, EUR)
    assert sig.side is None
    assert sig.proba == 0.5 and sig.confidence == 0.0


def test_signal_out_of_range_proba_clamped(ohlcv):
    s = Settings(_env_file=None, signal_engine_mode="OFF")
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = StrategyEngine(s, _FakeML(1.4)).evaluate("EURUSD", _noisy_up_df(), tick, EUR)
    assert sig.side is None
    assert sig.proba == 0.5 and sig.confidence == 0.0
    assert sig.reason == "engine_off"


def test_signal_insufficient_bars_rsi_unavailable(ohlcv):
    s = Settings(_env_file=None, signal_engine_mode="RULES")
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = StrategyEngine(s, _FakeML(0.99)).evaluate("EURUSD", ohlcv.iloc[:10].copy(), tick, EUR)
    assert sig.side is None
    assert "unavailable" in sig.reason


def test_signal_btc_spread_blocked_by_default_allowed_with_crypto_override():
    btc = SymbolSpec(symbol="BTCUSDm", base_symbol="BTCUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=1.0, stops_level=10000, spread_points=640, trade_tick_value=0.01, trade_tick_size=0.01)
    tick = type("T", (), {"bid": 67000.0, "ask": 67006.4})()
    df = _noisy_up_df()
    sig_default = StrategyEngine(Settings(_env_file=None), _FakeML(0.99)).evaluate("BTCUSD", df, tick, btc)
    assert sig_default.spread_points == 640
    assert "spread_too_high" in sig_default.reason
    sig_override = StrategyEngine(Settings(_env_file=None, max_spread_points_crypto=1500), _FakeML(0.99)).evaluate("BTCUSD", df, tick, btc)
    assert "spread_too_high" not in sig_override.reason


def test_manager_modify_profit_lock_uses_current_price():
    from src.core.models import Position

    rm = RiskManager(Settings(_env_file=None))
    pos = Position(ticket=1, symbol="EURUSDc", side="BUY", volume=0.01, price_open=1.07437, sl=1.07237, tp=1.07837, time=0)
    allowed = rm.evaluate_levels_modify(pos, 1.07500, 1.07837, EUR, current_price=1.07600)
    assert allowed.allowed
    rejected = rm.evaluate_levels_modify(pos, 1.07500, 1.07837, EUR)
    assert not rejected.allowed


def test_manager_modify_kill_allows_tightening_blocks_loosening_and_removal():
    from src.core.models import Position

    rm = RiskManager(Settings(_env_file=None))
    rm.activate_kill()
    pos = Position(ticket=1, symbol="EURUSDc", side="BUY", volume=0.01, price_open=1.07437, sl=1.07237, tp=1.07837, time=0)
    assert rm.evaluate_levels_modify(pos, 1.07350, 1.07837, EUR, current_price=1.07600).allowed
    loosened = rm.evaluate_levels_modify(pos, 1.07100, 1.07837, EUR, current_price=1.07600)
    assert not loosened.allowed and "kill_switch_active" in loosened.reasons
    removed = rm.evaluate_levels_modify(pos, 0.0, 1.07837, EUR, current_price=1.07600)
    assert not removed.allowed and "kill_switch_active" in removed.reasons
    tp_loosened = rm.evaluate_levels_modify(pos, None, 1.09837, EUR, current_price=1.07600)
    assert not tp_loosened.allowed and "kill_switch_active" in tp_loosened.reasons
    tp_tightened = rm.evaluate_levels_modify(pos, None, 1.07637, EUR, current_price=1.07600)
    assert tp_tightened.allowed


@pytest.mark.asyncio
async def test_manager_margin_free_zero_rejected():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    rm = RiskManager(Settings(_env_file=None))
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=0.0, is_cent=False, connected=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, entry_price=1.085)
    dec = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=100.0, spread_points=6, trades_today=0)
    assert not dec.allowed and "insufficient_margin" in dec.reasons


@pytest.mark.asyncio
async def test_manager_spec_missing_rejected_without_crash():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    rm = RiskManager(Settings(_env_file=None, allow_min_lot_override=True))
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=500, is_cent=False, connected=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, entry_price=1.085)
    dec = await rm.evaluate_order(req, None, acct, [], trades_today=0)
    assert not dec.allowed and dec.reasons == ["spec_missing"]


def test_manager_daily_rollover_resets_anchors():
    from datetime import datetime, timedelta, timezone

    from src.core.models import AccountState, TradeMode

    rm = RiskManager(Settings(_env_file=None))
    rm.day_start_equity = 1000.0
    rm.peak_equity = 1000.0
    rm._anchor_date = datetime.now(timezone.utc).date() - timedelta(days=1)
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=920, equity=920, margin_free=920, is_cent=False, connected=True)
    rolled = rm.update_day(acct)
    assert rolled is True
    assert rm.day_start_equity == 920 and rm.peak_equity == 920
    assert rm.daily_loss_pct(acct) == 0.0


@pytest.mark.asyncio
async def test_manager_min_lot_override_respects_strategy_cap():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    rm = RiskManager(Settings(_env_file=None, allow_min_lot_override=True, max_strategy_lots=0.001, risk_per_trade_pct=0.01))
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=500, is_cent=False, connected=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, entry_price=1.085)
    dec = await rm.evaluate_order(req, EUR, acct, [], trades_today=0)
    assert not dec.allowed
    assert any("strategy_cap" in r for r in dec.reasons)


@pytest.mark.asyncio
async def test_manager_external_trades_count_toward_real_cent_cap():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    s = Settings(_env_file=None, allow_live_trading=True, allow_real_cent_trading=True)
    rm = RiskManager(s)
    acct = AccountState(currency="USC", trade_mode=TradeMode.REAL, balance=15000, equity=15000, margin_free=15000, is_cent=True, connected=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, entry_price=1.085)
    rm.sync_external_trades(3)
    dec = await rm.evaluate_order(req, EUR, acct, [], trades_today=0)
    assert not dec.allowed and dec.reasons == ["real_cent_max_trades"]
    rm.sync_external_trades(2)
    dec2 = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=100.0, trades_today=0)
    assert dec2.allowed


@pytest.mark.asyncio
async def test_fake_broker_deals_count_since_counts_external():
    import time as _time

    from src.core.config import get_settings
    from src.core.models import OrderRequest, Side

    fake = FakeBroker(balance=10000, currency="USD", is_cent=False)
    bot_magic = int(get_settings().magic_number)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, magic=bot_magic)
    res = await fake.open_position(req)
    assert res.ok
    now = int(_time.time())
    fake.deals.append({"ticket": 9999, "entry": "IN", "magic": 1, "time": now})
    counts = await fake.deals_count_since(now - 60)
    assert counts["total_entry"] == 2 and counts["bot_entry"] == 1
    future = await fake.deals_count_since(now + 60)
    assert future["total_entry"] == 0
    pos = fake.positions_list[0]
    await fake.close_position(pos)
    after_close = await fake.deals_count_since(now - 60)
    assert after_close["total_entry"] == 2


def test_manager_rollover_resets_external_counter_and_epoch():
    import time as _time
    from datetime import datetime, timedelta, timezone

    from src.core.models import AccountState, TradeMode

    rm = RiskManager(Settings(_env_file=None))
    rm.sync_external_trades(5)
    rm._anchor_date = datetime.now(timezone.utc).date() - timedelta(days=1)
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=500, is_cent=False, connected=True)
    rolled = rm.update_day(acct)
    assert rolled is True
    assert rm.external_trades_today == 0
    epoch = rm.day_epoch_start()
    assert epoch <= _time.time() and epoch > _time.time() - 86400


@pytest.mark.asyncio
async def test_manager_margin_usage_after_order_semantics():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    rm = RiskManager(Settings(_env_file=None, max_margin_usage_pct=30.0))
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin=100.0, margin_free=400.0, is_cent=False, connected=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, entry_price=1.085)
    rejected = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=60.0, spread_points=6, trades_today=0)
    assert not rejected.allowed
    assert any(r.startswith("margin_usage_after 32.0%") for r in rejected.reasons)
    allowed = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=40.0, spread_points=6, trades_today=0)
    assert allowed.allowed


def test_max_spread_for_symbol_resolution():
    s = Settings(_env_file=None, max_spread_points=250, max_spread_points_metals=500, max_spread_points_crypto=1500)
    assert s.max_spread_for_symbol("EURUSDm") == 250
    assert s.max_spread_for_symbol("XAUUSDm") == 500
    assert s.max_spread_for_symbol("BTCUSDm") == 1500
    assert s.max_spread_for_symbol("US30m") == 250
    s_default = Settings(_env_file=None)
    assert s_default.max_spread_for_symbol("XAUUSDm") == 300
    assert s_default.max_spread_for_symbol("BTCUSDm") == 300


def test_settings_empty_spread_overrides_to_none():
    s = Settings(_env_file=None, max_spread_points_metals="", max_spread_points_crypto="")
    assert s.max_spread_points_metals is None
    assert s.max_spread_points_crypto is None


@pytest.mark.asyncio
async def test_manager_btc_spread_gate_and_crypto_override():
    from src.core.models import AccountState, OrderRequest, Side, SymbolSpec, TradeMode

    btc = SymbolSpec(symbol="BTCUSDm", base_symbol="BTCUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=1.0, stops_level=10000, spread_points=640, trade_tick_value=0.01, trade_tick_size=0.01)
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=500, is_cent=False, connected=True)
    req = OrderRequest(symbol="BTCUSD", side=Side.BUY, volume=0.01, stop_loss_points=15000, take_profit_points=30000, entry_price=67000.0)
    blocked = await RiskManager(Settings(_env_file=None)).evaluate_order(req, btc, acct, [], spread_points=640, trades_today=0)
    assert not blocked.allowed and any(r.startswith("max_spread") for r in blocked.reasons)
    allowed = await RiskManager(Settings(_env_file=None, max_spread_points_crypto=1500)).evaluate_order(req, btc, acct, [], margin_estimate=100.0, spread_points=640, trades_today=0)
    assert allowed.allowed


def test_bot_config_payload_spread_overrides():
    from pydantic import ValidationError

    from src.api.schemas import BotConfigPayload

    assert BotConfigPayload().max_spread_points_metals is None
    assert BotConfigPayload().max_spread_points_crypto is None
    assert BotConfigPayload(max_spread_points_crypto=1500).max_spread_points_crypto == 1500
    with pytest.raises(ValidationError):
        BotConfigPayload(max_spread_points_metals=-1)


def test_account_snapshot_margin_usage_pct():
    from src.api.schemas import AccountSnapshot

    snap = AccountSnapshot(margin_used_raw=100.0, margin_free_raw=400.0, cent_scale=1.0, margin_used_standard=100.0)
    assert snap.margin_usage_pct == pytest.approx(20.0)

    snap_cent = AccountSnapshot(margin_used_raw=15000.0, margin_free_raw=15000.0, cent_scale=100.0, margin_used_standard=150.0)
    assert snap_cent.margin_usage_pct == pytest.approx(50.0)

    snap_zero = AccountSnapshot(margin_used_raw=0.0, margin_free_raw=0.0)
    assert snap_zero.margin_usage_pct == 0.0

    snap_only_free = AccountSnapshot(margin_used_raw=0.0, margin_free_raw=500.0)
    assert snap_only_free.margin_usage_pct == 0.0

    dumped = snap.model_dump(mode="json")
    assert dumped["margin_usage_pct"] == pytest.approx(20.0)
    assert dumped["margin_used_raw"] == 100.0
    assert dumped["margin_used_standard"] == 100.0


def _uptrend_df():
    import numpy as np
    x = np.arange(200)
    close = 1.0850 + x * 0.0003 + np.sin(x) * 0.001
    return pd.DataFrame({"time": pd.date_range("2026-01-01", periods=200, freq="5min", tz="UTC"), "open": close, "high": close + 0.001, "low": close - 0.001, "close": close, "tick_volume": 100})


def _downtrend_df():
    import numpy as np
    x = np.arange(200)
    close = 1.0850 - x * 0.0003 + np.sin(x) * 0.001
    return pd.DataFrame({"time": pd.date_range("2026-01-01", periods=200, freq="5min", tz="UTC"), "open": close, "high": close + 0.001, "low": close - 0.001, "close": close, "tick_volume": 100})


def test_signal_engine_off_by_default_neutral(ohlcv):
    s = Settings(_env_file=None)
    assert s.signal_engine_mode == "OFF"
    eng = StrategyEngine(s, None)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = eng.evaluate("EURUSD", ohlcv, tick, EUR)
    assert sig.side is None
    assert sig.reason == "engine_off"
    assert sig.stop_loss_points is None and sig.take_profit_points is None


def test_signal_rules_buy_when_uptrend_and_rsi_low():
    df = _uptrend_df()
    s = Settings(_env_file=None, signal_engine_mode="RULES", signal_rsi_buy_max=100)
    eng = StrategyEngine(s, None)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = eng.evaluate("EURUSD", df, tick, EUR)
    assert sig.side == Side.BUY
    assert sig.entry_price is not None
    assert sig.stop_loss_points is not None and sig.take_profit_points is not None
    assert "RULES_BUY" in sig.reason


def test_signal_rules_sell_when_downtrend_and_rsi_high():
    df = _downtrend_df()
    s = Settings(_env_file=None, signal_engine_mode="RULES", signal_rsi_sell_min=0)
    eng = StrategyEngine(s, None)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = eng.evaluate("EURUSD", df, tick, EUR)
    assert sig.side == Side.SELL
    assert "RULES_SELL" in sig.reason


def test_signal_kill_switch_blocks_signal(ohlcv):
    s = Settings(_env_file=None, signal_engine_mode="RULES")
    from src.risk.manager import RiskManager
    rm = RiskManager(s)
    rm.activate_kill()
    eng = StrategyEngine(s, None, risk_manager=rm)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = eng.evaluate("EURUSD", ohlcv, tick, EUR, kill_switch=True)
    assert sig.side is None
    assert sig.reason == "kill_switch_active"


def test_signal_spread_too_high_blocked(ohlcv):
    s = Settings(_env_file=None, signal_engine_mode="RULES", max_spread_points=5)
    eng = StrategyEngine(s, None)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08520})()
    sig = eng.evaluate("EURUSD", ohlcv, tick, EUR)
    assert sig.side is None
    assert "spread_too_high" in sig.reason


def test_signal_atr_stops_computed():
    df = _uptrend_df()
    s = Settings(_env_file=None, signal_engine_mode="ATR_HYBRID", signal_atr_sl_mult=1.5, signal_atr_tp_mult=3.0, signal_rsi_buy_max=100)
    eng = StrategyEngine(s, None)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = eng.evaluate("EURUSD", df, tick, EUR)
    assert sig.side == Side.BUY
    assert sig.stop_loss_points is not None and sig.stop_loss_points > 0
    assert sig.take_profit_points is not None and sig.take_profit_points > 0
    assert sig.take_profit_points >= sig.stop_loss_points * 2


def test_signal_ml_overlay_rejects_wrong_direction():
    class _ML:
        def predict_proba_latest(self, df):
            return 0.99
    df = _downtrend_df()
    s = Settings(_env_file=None, signal_engine_mode="ATR_HYBRID", signal_ml_overlay=True, signal_rsi_sell_min=0)
    eng = StrategyEngine(s, _ML())
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = eng.evaluate("EURUSD", df, tick, EUR)
    assert sig.side is None
    assert "ML_REJECT_SELL" in sig.reason


def test_signal_min_confidence_blocks():
    df = _uptrend_df()
    s = Settings(_env_file=None, signal_engine_mode="RULES", signal_min_confidence=0.99, signal_rsi_buy_max=100)
    eng = StrategyEngine(s, None)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = eng.evaluate("EURUSD", df, tick, EUR)
    assert sig.side is None
    assert "conf_below_min" in sig.reason


def test_signal_stops_computed_and_validated():
    df = _uptrend_df()
    s = Settings(_env_file=None, signal_engine_mode="RULES", signal_rsi_buy_max=100)
    eng = StrategyEngine(s, None)
    tick = type("T", (), {"bid": 1.0850, "ask": 1.08506})()
    sig = eng.evaluate("EURUSD", df, tick, EUR)
    assert sig.side == Side.BUY
    assert sig.stop_loss_points is not None
    assert sig.take_profit_points is not None
