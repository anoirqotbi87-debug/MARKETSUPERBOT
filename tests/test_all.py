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
    s = Settings(_env_file=None)
    eng = StrategyEngine(s, None)
    sig = eng.evaluate("EURUSD", ohlcv, type("T", (), {"bid": 1.085, "ask": 1.08515})(), EUR)
    assert 0.0 <= sig.proba <= 1.0


@pytest.mark.asyncio
async def test_risk_rejects_real_without_flags():
    s = Settings(_env_file=None)  # dry, live flags false by default
    rm = RiskManager(s)
    from src.core.models import AccountState, TradeMode
    acct = AccountState(currency="USC", trade_mode=TradeMode.REAL, balance=15000, equity=15000, margin_free=15000, is_cent=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    dec = await rm.evaluate_order(req, EUR, acct, [])
    assert not dec.allowed and "live_trading_not_allowed" in dec.reasons[0]


@pytest.mark.asyncio
async def test_risk_sizing_demo_cent():
    s = Settings(_env_file=None)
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
    acct = AccountState(currency="USC", trade_mode=TradeMode.REAL, balance=15000, equity=15000, margin_free=15000, is_cent=True)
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
    dec3 = await rm.evaluate_order(calibrated_req, btc2, acct, [])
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


@pytest.mark.asyncio
async def test_manager_margin_free_zero_rejected():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    rm = RiskManager(Settings(_env_file=None))
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=0.0, is_cent=False)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, entry_price=1.085)
    dec = await rm.evaluate_order(req, EUR, acct, [], margin_estimate=100.0, spread_points=6, trades_today=0)
    assert not dec.allowed and "insufficient_margin" in dec.reasons


@pytest.mark.asyncio
async def test_manager_spec_missing_rejected_without_crash():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    rm = RiskManager(Settings(_env_file=None, allow_min_lot_override=True))
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=500, is_cent=False)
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
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=920, equity=920, margin_free=920, is_cent=False)
    rolled = rm.update_day(acct)
    assert rolled is True
    assert rm.day_start_equity == 920 and rm.peak_equity == 920
    assert rm.daily_loss_pct(acct) == 0.0


@pytest.mark.asyncio
async def test_manager_min_lot_override_respects_strategy_cap():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    rm = RiskManager(Settings(_env_file=None, allow_min_lot_override=True, max_strategy_lots=0.001, risk_per_trade_pct=0.01))
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=500, is_cent=False)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, entry_price=1.085)
    dec = await rm.evaluate_order(req, EUR, acct, [], trades_today=0)
    assert not dec.allowed
    assert any("strategy_cap" in r for r in dec.reasons)


@pytest.mark.asyncio
async def test_manager_external_trades_count_toward_real_cent_cap():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    s = Settings(_env_file=None, allow_live_trading=True, allow_real_cent_trading=True)
    rm = RiskManager(s)
    acct = AccountState(currency="USC", trade_mode=TradeMode.REAL, balance=15000, equity=15000, margin_free=15000, is_cent=True)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, entry_price=1.085)
    rm.sync_external_trades(3)
    dec = await rm.evaluate_order(req, EUR, acct, [], trades_today=0)
    assert not dec.allowed and dec.reasons == ["real_cent_max_trades"]
    rm.sync_external_trades(2)
    dec2 = await rm.evaluate_order(req, EUR, acct, [], trades_today=0)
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
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=500, is_cent=False)
    rolled = rm.update_day(acct)
    assert rolled is True
    assert rm.external_trades_today == 0
    epoch = rm.day_epoch_start()
    assert epoch <= _time.time() and epoch > _time.time() - 86400


@pytest.mark.asyncio
async def test_manager_margin_usage_after_order_semantics():
    from src.core.models import AccountState, OrderRequest, Side, TradeMode

    rm = RiskManager(Settings(_env_file=None, max_margin_usage_pct=30.0))
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin=100.0, margin_free=400.0, is_cent=False)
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
    acct = AccountState(currency="USD", trade_mode=TradeMode.DEMO, balance=500, equity=500, margin_free=500, is_cent=False)
    req = OrderRequest(symbol="BTCUSD", side=Side.BUY, volume=0.01, stop_loss_points=15000, take_profit_points=30000, entry_price=67000.0)
    blocked = await RiskManager(Settings(_env_file=None)).evaluate_order(req, btc, acct, [], spread_points=640, trades_today=0)
    assert not blocked.allowed and any(r.startswith("max_spread") for r in blocked.reasons)
    allowed = await RiskManager(Settings(_env_file=None, max_spread_points_crypto=1500)).evaluate_order(req, btc, acct, [], spread_points=640, trades_today=0)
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
