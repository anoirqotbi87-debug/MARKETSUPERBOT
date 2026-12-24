from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from src.core.config import Settings
from src.core.models import AccountState, OrderRequest, Position, Side, SymbolSpec, TradeMode
from src.risk.manager import RiskManager
from src.strategy.signals import StrategyEngine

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


class FakeML:
    def __init__(self, proba):
        self.proba = proba

    def predict_proba_latest(self, df):
        return self.proba


def market_df(periods=400):
    x = np.arange(periods)
    close = 1.0850 + x * 0.0003 + np.sin(x) * 0.001
    return pd.DataFrame({
        "time": pd.date_range("2026-01-01", periods=periods, freq="5min", tz="UTC"),
        "open": close,
        "high": close + 0.001,
        "low": close - 0.001,
        "close": close,
        "tick_volume": 100 + (x % 7) * 10,
    })


def account(equity):
    return AccountState(
        currency="USD",
        trade_mode=TradeMode.DEMO,
        balance=equity,
        equity=equity,
        margin=0.0,
        margin_free=equity,
        connected=True,
    )


def request():
    return OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.01,
        stop_loss_points=150,
        take_profit_points=300,
        entry_price=1.085,
    )


def test_signal_returns_computed_ml_probability():
    settings = Settings(
        _env_file=None,
        signal_engine_mode="RULES",
        signal_ml_overlay=True,
        signal_rsi_buy_max=100,
    )
    signal = StrategyEngine(settings, FakeML(0.91)).evaluate(
        "EURUSD",
        market_df(200),
        type("Tick", (), {"bid": 1.0850, "ask": 1.08506})(),
        EUR,
    )

    assert signal.side == Side.BUY
    assert signal.proba == pytest.approx(0.91)


def test_train_walk_forward_passes_explicit_cost(monkeypatch):
    from src.ml.model import MLModel

    captured = {}

    def fake_labels(df, horizon=12, atr_mult=1.0, cost=0.0, **kwargs):
        captured["cost"] = cost
        return pd.DataFrame(
            {
                "label": np.ones(len(df)),
                "move_atr": np.ones(len(df)),
                "cost_atr": np.full(len(df), cost),
            },
            index=df.index,
        )

    monkeypatch.setattr("src.ml.labels.triple_barrier_labels", fake_labels)
    def fake_evaluate(datasets, *args, **kwargs):
        captured["dataset"] = datasets[0]
        return {"numpy_logistic": {"pooled": {"n": 10}}}

    monkeypatch.setattr("src.ml.evaluation.evaluate_models", fake_evaluate)
    model = MLModel()
    monkeypatch.setattr(model.model, "fit", lambda X, y: model.model)

    metrics = model.train_walk_forward(market_df(), cost=0.05)

    assert captured["cost"] == pytest.approx(0.05)
    assert metrics["cost"] == pytest.approx(0.05)
    assert metrics["cost_explicit"] is True
    assert captured["dataset"]["n_rows"] == 400
    assert len(captured["dataset"]["row_ids"]) == len(captured["dataset"]["y"])


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["stop_loss_points", "take_profit_points"])
@pytest.mark.parametrize("value", [-1.0, float("nan"), float("inf")])
async def test_risk_rejects_invalid_explicit_sl_tp(field, value):
    manager = RiskManager(Settings(_env_file=None))
    req = replace(request(), **{field: value})

    decision = await manager.evaluate_order(req, EUR, account(1000), [], margin_estimate=100)

    assert not decision.allowed
    assert "invalid_sl_tp_points" in decision.reasons


@pytest.mark.asyncio
async def test_min_lot_override_cannot_exceed_risk_budget():
    manager = RiskManager(Settings(_env_file=None, allow_min_lot_override=True, risk_per_trade_pct=1.0))

    decision = await manager.evaluate_order(
        request(),
        EUR,
        account(100),
        [],
        margin_estimate=1,
        spread_points=0,
    )

    assert not decision.allowed
    assert any("budget" in reason for reason in decision.reasons)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kwargs",
    [
        {"spread_points": 40},
        {"spread_points": 20, "gap_points": 40, "commission_per_lot": 3},
    ],
)
async def test_evaluate_order_enforces_conservative_risk_budget(kwargs):
    manager = RiskManager(Settings(_env_file=None, risk_per_trade_pct=1.0))

    decision = await manager.evaluate_order(
        request(),
        EUR,
        account(180),
        [],
        margin_estimate=1,
        **kwargs,
    )

    assert not decision.allowed
    assert any("risk_budget_exceeded" in reason for reason in decision.reasons)


@pytest.mark.asyncio
async def test_total_lots_cap_is_applied_per_asset_class():
    manager = RiskManager(
        Settings(
            _env_file=None,
            risk_per_trade_pct=1.0,
            max_total_lots=0.10,
            max_open_positions=5,
            max_positions_per_symbol=5,
        )
    )
    positions = [
        Position(ticket=1, symbol="EURUSD", side="BUY", volume=0.08, price_open=1.08),
        Position(ticket=2, symbol="BTCUSD", side="BUY", volume=0.08, price_open=67000),
    ]

    decision = await manager.evaluate_order(
        request(),
        EUR,
        account(150),
        positions,
        margin_estimate=1,
        spread_points=0,
    )

    assert decision.allowed


@pytest.mark.asyncio
async def test_total_lots_cap_still_applies_within_asset_class():
    manager = RiskManager(
        Settings(
            _env_file=None,
            risk_per_trade_pct=1.0,
            max_total_lots=0.10,
            max_open_positions=5,
            max_positions_per_symbol=5,
        )
    )
    positions = [Position(ticket=1, symbol="EURUSD", side="BUY", volume=0.095, price_open=1.08)]

    decision = await manager.evaluate_order(
        request(),
        EUR,
        account(150),
        positions,
        margin_estimate=1,
        spread_points=0,
    )

    assert not decision.allowed
    assert any("max_total_lots" in reason for reason in decision.reasons)


@pytest.mark.asyncio
async def test_zero_loss_per_lot_is_rejected_even_with_min_lot_override():
    manager = RiskManager(Settings(_env_file=None, allow_min_lot_override=True))
    spec = replace(EUR, trade_tick_value=0.0, trade_tick_size=0.0, trade_contract_size=0.0)

    decision = await manager.evaluate_order(
        request(),
        spec,
        account(100),
        [],
        margin_estimate=1,
        spread_points=0,
    )

    assert not decision.allowed
    assert decision.reasons == ["loss_per_lot_zero"]


def test_risk_state_restores_daily_anchors(tmp_path):
    import json

    path = tmp_path / "risk.json"
    settings = Settings(_env_file=None)
    first = RiskManager(settings, state_path=str(path))
    acct = replace(account(1000), login=123, server="test-server")
    first.update_day(acct)
    acct = replace(acct, balance=950, equity=950, margin_free=950)
    first.update_day(acct)

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert len(payload["account"]) == 64

    second = RiskManager(settings, state_path=str(path))
    rolled = second.update_day(acct)

    assert rolled is False
    assert second.day_start_equity == 1000
    assert second.daily_loss_pct(acct) == pytest.approx(5.0)


def test_risk_state_does_not_restore_for_another_account(tmp_path):
    path = tmp_path / "risk.json"
    settings = Settings(_env_file=None)
    first = RiskManager(settings, state_path=str(path))
    first.update_day(replace(account(1000), login=123, server="test-server"))

    second = RiskManager(settings, state_path=str(path))
    other = replace(account(500), login=456, server="test-server")
    rolled = second.update_day(other)

    assert rolled is False
    assert second.day_start_equity == 500


@pytest.mark.asyncio
async def test_risk_state_invalid_file_blocks_orders(tmp_path):
    path = tmp_path / "risk.json"
    path.write_text("{invalid", encoding="utf-8")
    manager = RiskManager(Settings(_env_file=None), state_path=str(path))

    decision = await manager.evaluate_order(request(), EUR, account(1000), [], margin_estimate=100)

    assert not decision.allowed
    assert "risk_state_invalid" in decision.reasons


def test_training_cost_components_include_commission_slippage_and_swap():
    from src.ml.costs import training_cost_components

    components = training_cost_components(
        10,
        EUR.point,
        slippage_points=2,
        commission_bps=1,
        reference_price=1.085,
        spec=EUR,
        swap_per_lot=1,
    )

    assert components["spread"] == pytest.approx(0.0001)
    assert components["slippage_round_trip"] == pytest.approx(0.00004)
    assert components["commission_round_trip"] > 0
    assert components["swap"] == pytest.approx(0.00001)
    assert components["total"] == pytest.approx(sum(components[key] for key in ("spread", "slippage_round_trip", "commission_round_trip", "swap")))


def test_evaluate_models_exposes_metrics_for_every_fold():
    from src.ml.evaluation import evaluate_models

    class Maker:
        classes_ = (0, 1)

        def fit(self, X, y):
            return self

        def predict_proba(self, X):
            p = np.full(len(X), 0.8)
            return np.column_stack([1.0 - p, p])

    n = 240
    dataset = {
        "symbol": "EURUSD",
        "X": np.arange(n * 2, dtype=float).reshape(n, 2),
        "y": np.arange(n) % 2,
        "move_atr": np.ones(n),
        "cost_atr": np.zeros(n),
    }

    result = evaluate_models([dataset], {"fake": Maker}, n_folds=2)["fake"]

    assert len(result["folds"]["EURUSD"]) == 2
    assert all({"train_end", "test_start", "test_end", "auc"} <= set(fold) for fold in result["folds"]["EURUSD"])


def test_promotion_gate_rejects_one_weak_fold():
    from src.ml.evaluation import promotion_gate

    good = {
        "auc": 0.7,
        "selective_net_expectancy_atr": 0.1,
        "selective_coverage": 0.2,
        "selective_n": 40,
    }
    result = {
        "pooled": good,
        "per_symbol": {"EURUSD": good},
        "folds": {"EURUSD": [good, dict(good, selective_n=0)]},
    }
    assert not promotion_gate(result)
    result["folds"]["EURUSD"] = [good, good]
    assert promotion_gate(result)
