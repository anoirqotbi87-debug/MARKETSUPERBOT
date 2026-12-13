import pandas as pd
import pytest

from src.brokers.mt5_exness.fake import FakeBroker
from src.brokers.mt5_exness.normalize import normalize_volume, sl_tp_prices
from src.core.cent import CentConverter
from src.core.config import Settings
from src.core.models import OrderRequest, Side, SymbolSpec
from src.data.features import build_features
from src.ml.model import MLModel
from src.risk.manager import RiskManager
from src.strategy.signals import StrategyEngine


EUR = SymbolSpec(symbol="EURUSDc", base_symbol="EURUSD", digits=5, point=0.00001, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100000, stops_level=20, spread_points=15, trade_tick_value=1.0, trade_tick_size=0.00001)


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
    s = Settings()
    eng = StrategyEngine(s, None)
    sig = eng.evaluate("EURUSD", ohlcv, type("T", (), {"bid": 1.085, "ask": 1.08515})(), EUR)
    assert 0.0 <= sig.proba <= 1.0


@pytest.mark.asyncio
async def test_risk_rejects_real_without_flags():
    s = Settings()  # dry, live flags false by default
    rm = RiskManager(s)
    from src.core.models import AccountState, TradeMode
    acct = AccountState(currency="USC", trade_mode=TradeMode.REAL, balance=15000, equity=15000, margin_free=15000, is_cent=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    dec = await rm.evaluate_order(req, EUR, acct, [])
    assert not dec.allowed and "live_trading_not_allowed" in dec.reasons[0]


@pytest.mark.asyncio
async def test_risk_sizing_demo_cent():
    s = Settings()
    rm = RiskManager(s)
    from src.core.models import AccountState, TradeMode
    acct = AccountState(currency="USC", trade_mode=TradeMode.DEMO, balance=15000, equity=15000, margin_free=15000, is_cent=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    dec = await rm.evaluate_order(req, EUR, acct, [])
    assert dec.allowed and dec.volume >= EUR.volume_min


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
async def test_api_health_and_state(monkeypatch):
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    from fastapi.testclient import TestClient
    from src.api.app import app
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200 and h.json()["ok"] is True
        st = client.get("/state")
        assert st.status_code == 200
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
    for k in ("ALLOW_LIVE_TRADING", "ALLOW_REAL_CENT_TRADING", "DRY_RUN"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=None)
    assert s.allow_live_trading is False
    assert s.allow_real_cent_trading is False
    assert s.dry_run is True


@pytest.mark.asyncio
async def test_risk_kill_drawdown_spread_and_real_cent_caps():
    s = Settings(_env_file=None)
    s.allow_live_trading = True
    s.allow_real_cent_trading = True
    from src.core.models import AccountState, Position, TradeMode
    rm = RiskManager(s)
    acct = AccountState(currency="USC", trade_mode=TradeMode.REAL, balance=15000, equity=15000, margin_free=15000, is_cent=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    rm.activate_kill()
    dec = await rm.evaluate_order(req, EUR, acct, [])
    assert not dec.allowed and dec.reasons[0] == "kill_switch_active"
    rm.deactivate_kill()
    dec = await rm.evaluate_order(req, EUR, acct, [], spread_points=9999)
    assert not dec.allowed and "max_spread" in dec.reasons[0]
    rm.update_day(acct)
    acct.equity = 14000
    dec = await rm.evaluate_order(req, EUR, acct, [])
    assert not dec.allowed and "max_daily_loss" in dec.reasons[0]
    acct.equity = 15000
    dec = await rm.evaluate_order(req, EUR, acct, [], trades_today=s.real_cent_max_trades)
    assert not dec.allowed and dec.reasons[0] == "real_cent_max_trades"
    dec = await rm.evaluate_order(req, EUR, acct, [])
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
    from fastapi.testclient import TestClient
    from src.api.app import app
    with TestClient(app) as client:
        bad = client.post("/api/positions/987654321/levels", json={
            "ticket": 987654321, "request_id": "t-bad", "symbol": "EURUSDc",
            "sl": 1.0900, "tp": 1.0870, "source": "CHART_DRAG",
            "client_timestamp": "2026-12-13T00:00:00Z", "expected_version": 0,
        })
        assert bad.status_code == 200
        assert bad.json()["ok"] is False
        assert bad.json()["rollback_to"]["sl"] == 1.083
        ok = client.post("/api/positions/987654321/levels", json={
            "ticket": 987654321, "request_id": "t-ok", "symbol": "EURUSDc",
            "sl": 1.0840, "tp": 1.0880, "source": "CHART_DRAG",
            "client_timestamp": "2026-12-13T00:00:00Z", "expected_version": 0,
        })
        assert ok.status_code == 200 and ok.json()["ok"] is True
        assert ok.json()["impact"] is not None
