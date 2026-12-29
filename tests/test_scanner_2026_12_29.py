"""Scanner de decisions (2026-12-29) : classification des motifs, journal
thread-safe, instrumentation de cycle_symbol (reel/paper execute, rejete,
bloque, echoue), snapshot provider et filtres API."""

import asyncio
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.api import routes
from src.api.provider import TelemetryProvider
from src.api.routes import RealTelemetryProvider
from src.brokers.mt5_exness.bridge import BrokerOutcomeUnknownError
from src.core.config import Settings
from src.core.models import OrderResult, OrderStatus, Side, SymbolSpec, Tick
from src.core.scanner import (
    ScanRecorder,
    classify_risk_reason,
    classify_strategy_reason,
    empty_scanner_snapshot,
    infer_signal_side,
)
from src.main import BotOrchestrator
from src.risk.manager import RiskManager
from src.strategy.signals import StrategyEngine

MAGIC = 20261211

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


def _uptrend_df(rows: int = 200) -> pd.DataFrame:
    x = np.arange(rows)
    close = 1.0850 + x * 0.0003 + np.sin(x) * 0.001
    idx = pd.date_range("2026-01-01", periods=rows, freq="5min", tz="UTC")
    return pd.DataFrame({"time": idx, "open": close, "high": close + 0.001, "low": close - 0.001, "close": close, "tick_volume": 100})


# --- Classifieurs -----------------------------------------------------------


def test_infer_signal_side_from_side_or_reason():
    assert infer_signal_side("buy", "") == "BUY"
    assert infer_signal_side(None, "RULES_BUY rr_below_min") == "BUY"
    assert infer_signal_side(None, "ML_REJECT_SELL proba=0.80") == "SELL"
    assert infer_signal_side(None, "spread_too_high 40>25") is None
    assert infer_signal_side(None, None) is None


@pytest.mark.parametrize(
    "reason,expected",
    [
        ("ML_REJECT_BUY proba=0.400<0.620", "ml_confidence_low"),
        ("ML_REJECT_SELL proba=0.800<0.620", "ml_confidence_low"),
        ("spread_too_high 40>25", "spread_too_high"),
        ("kill_switch_active", "kill_switch_active"),
        ("engine_off", "engine_off"),
        ("insufficient_bars 12<50", "insufficient_bars"),
        ("stops_invalid", "stops_invalid"),
        ("sl_too_close_stops_level 10<20", "stops_invalid"),
        ("tp_too_close_stops_level 10<20", "stops_invalid"),
        ("rr_below_min 0.50<1.00", "rr_below_min"),
        ("conf_below_min 0.40<0.55", "conf_below_min"),
        ("RULES_BUY", "no_direction"),
        ("RULES_SELL", "no_direction"),
        ("", "no_direction"),
        (None, "no_direction"),
    ],
)
def test_classify_strategy_reason(reason, expected):
    assert classify_strategy_reason(reason) == expected


@pytest.mark.parametrize(
    "message,expected",
    [
        ("kill_switch_active", "kill_switch_active"),
        ("max_spread 40 > 25", "spread_too_high"),
        ("spread_too_high 40>25", "spread_too_high"),
        ("max_open_positions 14 >= 14", "max_positions_reached"),
        ("max_positions_per_symbol 1 >= 1", "max_positions_reached"),
        ("max_total_lots 1.00 >= 1.00", "max_total_lots"),
        ("max_daily_loss 5.00% >= 5.00%", "max_daily_loss"),
        ("max_drawdown 8.00% >= 8.00%", "max_drawdown"),
        ("max_margin_usage 60.00% >= 60.00%", "margin_limit"),
        ("insufficient_margin required=12.0 free=3.0", "margin_limit"),
        ("max_trades_per_day 45 >= 45", "max_trades_per_day"),
        ("real_cent_max_trades 45 >= 45", "max_trades_per_day"),
        ("risk_budget_exceeded risk=2.0 > 1.0", "risk_budget"),
        ("min_lot_risk_exceeds_budget 1.2 > 1.0", "risk_budget"),
        ("volume_below_min 0.001 < 0.01", "risk_budget"),
        ("real_cent_not_allowed", "live_trading_not_allowed"),
        ("live_trading_not_allowed", "live_trading_not_allowed"),
        ("account_disconnected", "account_unavailable"),
        ("account_trade_mode_unknown", "account_unavailable"),
        ("invalid_sl_tp_points", "stops_invalid"),
        ("risk_state_invalid", "risk_state_invalid"),
        ("spec_missing EURUSD", "spec_missing"),
        ("broker_timeout; detail", "broker_timeout"),
        ("", "unknown"),
    ],
)
def test_classify_risk_reason(message, expected):
    assert classify_risk_reason(message) == expected


# --- ScanRecorder -----------------------------------------------------------


def test_recorder_records_stats_snapshot_and_changes():
    clock = {"t": 1000.0}
    rec = ScanRecorder(maxlen=5, clock=lambda: clock["t"])
    first = rec.record(symbol="EURUSD", status="rejected", reason_code="no_direction", detail="RULES_SELL", confidence=0.3, proba=0.4, spread_points=12)
    assert first["id"] == 1 and first["side"] is None and first["volume"] is None
    clock["t"] += 1
    exe = rec.record(
        symbol="XAUUSD",
        status="executed",
        reason_code="order_filled",
        side="buy",
        detail="ordre execute ticket=777 volume=0.01 prix=1.085",
        confidence=0.7,
        proba=0.81,
        direction_proba=0.81,
        threshold=0.62,
        ticket=777,
        volume=0.01,
        price=1.085,
    )
    assert exe["side"] == "BUY" and exe["status"] == "executed"

    stats = rec.stats()
    assert stats["scanned"] == 2
    assert stats["executed"] == 1 and stats["rejected"] == 1
    assert stats["signals"] == 1
    assert stats["by_reason"] == {"no_direction": 1, "order_filled": 1}
    assert stats["by_symbol"]["XAUUSD"]["executed"] == 1
    assert stats["by_symbol"]["XAUUSD"]["last_status"] == "executed"
    assert stats["last_execution"]["ticket"] == 777
    assert rec.max_seq == 2

    # changes_since : uniquement les ids posterieurs, ordre chronologique
    assert [r["id"] for r in rec.changes_since(1)] == [2]
    assert [r["id"] for r in rec.changes_since(0)] == [1, 2]
    assert rec.changes_since(2) == []

    snap = rec.snapshot(limit=1)
    assert snap["max_seq"] == 2
    assert [r["id"] for r in snap["records"]] == [2]  # plus recent d'abord
    assert snap["stats"]["executed"] == 1

    # buffer borne : 5 max
    for i in range(7):
        clock["t"] += 1
        rec.record(symbol="GBPUSD", status="blocked", reason_code="loss_cooldown", detail=str(i))
    assert rec.max_seq == 9
    assert len(rec.snapshot(limit=100)["records"]) == 5
    assert rec.snapshot(limit=100)["records"][0]["id"] == 9
    assert rec.stats()["blocked"] == 7


def test_recorder_normalizes_invalid_inputs():
    rec = ScanRecorder()
    r = rec.record(symbol=None, status="weird", reason_code=None, direction_proba=None, confidence=5.0, proba=-1, threshold=None, ticket=0, volume=None, price=0)
    assert r["status"] == "rejected"
    assert r["symbol"] == ""
    assert r["reason_code"] == "unknown"
    assert r["confidence"] == 1.0
    assert r["proba"] == 0.0
    assert r["direction_proba"] is None
    assert r["threshold"] == 0.62
    assert r["ticket"] is None and r["price"] is None
    assert isinstance(r["detail"], str)


def test_empty_scanner_snapshot_and_base_provider_defaults():
    snap = empty_scanner_snapshot()
    assert snap["records"] == [] and snap["max_seq"] == 0
    assert snap["stats"]["scanned"] == 0 and snap["stats"]["last_execution"] is None

    provider = routes.MockExnessCentStream()
    sample = provider.get_scanner_snapshot(limit=10)
    assert sample["records"] == [] and sample["stats"]["scanned"] == 0
    assert provider.get_symbols()


# --- Orchestrateur : une decision par cycle ---------------------------------


class _Bus:
    def __init__(self):
        self.events = []

    async def publish(self, topic, payload):
        self.events.append((topic, payload))


class _State:
    def __init__(self):
        self.data = {"running": True, "paused": False, "kill_switch": False, "trades_today": 0, "ticks": {}}

    def snapshot(self):
        return dict(self.data)

    def update(self, **kwargs):
        self.data.update(kwargs)

    def set_tick(self, symbol, payload):
        self.data["ticks"][symbol] = payload


class _Broker:
    def __init__(self, df, tick_time=1_700_000_000):
        self.df = df
        self.tick_time = tick_time
        self.deals = []

    async def spec(self, symbol):
        return EUR

    async def tick(self, symbol):
        return Tick(symbol=symbol, bid=1.0850, ask=1.08505, time=self.tick_time, point=0.00001)

    async def rates(self, symbol, count=300):
        return self.df

    async def history_deals(self, days=1):
        return list(self.deals)


def _make_orchestrator(execute_fn, broker=None, strategy=None, **overrides):
    settings = Settings(
        _env_file=None,
        signal_engine_mode="RULES",
        signal_rsi_buy_max=100.0,
        signal_closed_bar_only=True,
        one_entry_per_symbol_per_bar=True,
        loss_cooldown_minutes=15,
        reconcile_block_minutes=15,
        magic_number=MAGIC,
        **overrides,
    )
    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.state = _State()
    orch.bus = _Bus()
    orch.risk = RiskManager(settings, state_path=None)
    orch.broker = broker or _Broker(_uptrend_df(200))
    orch.strategy = strategy or StrategyEngine(settings, None, orch.risk)
    orch._rates_cache = {}
    orch._last_entry_bar = {}
    orch._entry_block_until = {}
    orch._cooldown_until = {}
    orch._cooldown_last_sync = 0.0
    orch.execute = execute_fn
    assert not hasattr(orch, "scanner")  # attache paresseusement via _scan_recorder()
    return orch


def _rejecting_strategy(reason: str, proba: float = 0.4):
    def evaluate(symbol, df, tick, spec):
        return SimpleNamespace(
            symbol=symbol,
            side=None,
            proba=proba,
            confidence=0.3,
            reason=reason,
            spread_points=18,
            stop_loss_points=None,
            take_profit_points=None,
        )

    return SimpleNamespace(evaluate=evaluate)


def _filled_execute(calls=None, ticket=555, volume=0.01, price=1.0851):
    async def fake_execute(req):
        if calls is not None:
            calls.append(req)
        return OrderResult(ok=True, status=OrderStatus.FILLED, ticket=ticket, volume=volume, filled_volume=volume, price=price)

    return fake_execute


@pytest.mark.asyncio
async def test_cycle_records_rejected_ml_confidence_low():
    orch = _make_orchestrator(None, strategy=_rejecting_strategy("ML_REJECT_BUY proba=0.400<0.620", proba=0.4))
    await orch.cycle_symbol("EURUSD")
    snap = orch.scanner.snapshot()
    assert len(snap["records"]) == 1
    rec = snap["records"][0]
    assert rec["status"] == "rejected"
    assert rec["reason_code"] == "ml_confidence_low"
    assert rec["side"] == "BUY"
    assert rec["proba"] == 0.4
    assert rec["direction_proba"] is None  # overlay ML inactif
    assert rec["detail"] == "ML_REJECT_BUY proba=0.400<0.620"
    assert snap["stats"]["rejected"] == 1 and snap["stats"]["executed"] == 0


@pytest.mark.asyncio
async def test_cycle_records_executed_with_ticket_volume_price():
    calls = []
    orch = _make_orchestrator(_filled_execute(calls, ticket=555, volume=0.01, price=1.0851))
    await orch.cycle_symbol("EURUSD")
    assert len(calls) == 1
    snap = orch.scanner.snapshot()
    rec = snap["records"][0]
    assert rec["status"] == "executed"
    assert rec["reason_code"] == "order_filled"
    assert rec["side"] == "BUY"
    assert rec["ticket"] == 555 and rec["volume"] == 0.01 and rec["price"] == 1.0851
    assert "ticket=555" in rec["detail"]
    assert snap["stats"]["executed"] == 1 and snap["stats"]["signals"] == 1
    assert snap["stats"]["last_execution"]["ticket"] == 555
    assert snap["stats"]["by_symbol"]["EURUSD"]["last_status"] == "executed"


@pytest.mark.asyncio
async def test_cycle_records_second_entry_blocked_one_entry_per_bar():
    calls = []
    orch = _make_orchestrator(_filled_execute(calls))
    await orch.cycle_symbol("EURUSD")
    await orch.cycle_symbol("EURUSD")
    assert len(calls) == 1
    snap = orch.scanner.snapshot()
    assert [r["status"] for r in snap["records"]] == ["blocked", "executed"]
    assert snap["records"][0]["reason_code"] == "one_entry_per_bar"
    assert snap["stats"]["scanned"] == 2 and snap["stats"]["executed"] == 1 and snap["stats"]["blocked"] == 1


@pytest.mark.asyncio
async def test_cycle_records_risk_rejection_before_any_order():
    async def fake_execute(req):
        return OrderResult(ok=False, status=OrderStatus.FAILED, ticket=None, message="max_open_positions 14 >= 14")

    orch = _make_orchestrator(fake_execute)
    await orch.cycle_symbol("EURUSD")
    rec = orch.scanner.snapshot()["records"][0]
    assert rec["status"] == "rejected"
    assert rec["reason_code"] == "max_positions_reached"
    assert rec["detail"] == "max_open_positions 14 >= 14"
    assert rec["ticket"] is None


def _buy_strategy():
    def evaluate(symbol, df, tick, spec):
        return SimpleNamespace(
            symbol=symbol,
            side=Side.BUY,
            proba=0.7,
            confidence=0.8,
            reason="RULES_BUY + ML_OK proba=0.700",
            spread_points=10,
            stop_loss_points=150,
            take_profit_points=300,
        )

    return SimpleNamespace(evaluate=evaluate)


@pytest.mark.asyncio
async def test_cycle_records_blocked_kill_switch_pause_and_not_running():
    calls = []
    orch = _make_orchestrator(_filled_execute(calls), strategy=_buy_strategy())
    orch.risk.activate_kill()
    await orch.cycle_symbol("EURUSD")
    assert calls == []
    orch.risk.kill_switch = False
    orch.state.update(paused=True)
    await orch.cycle_symbol("EURUSD")
    orch.state.update(paused=False, running=False)
    await orch.cycle_symbol("EURUSD")
    assert calls == []
    snap = orch.scanner.snapshot()
    assert [r["status"] for r in snap["records"]] == ["blocked", "blocked", "blocked"]
    assert [r["reason_code"] for r in reversed(snap["records"])] == [
        "kill_switch_active",
        "bot_paused",
        "bot_not_running",
    ]
    assert snap["stats"]["blocked"] == 3 and snap["stats"]["signals"] == 3


@pytest.mark.asyncio
async def test_cycle_records_blocked_cooldown_and_reconciliation():
    calls = []
    broker = _Broker(_uptrend_df(200))
    now = int(time.time())
    broker.deals = [{"entry": 1, "magic": MAGIC, "profit": -2.5, "time": now, "symbol": "EURUSDc", "ticket": 77}]
    orch = _make_orchestrator(_filled_execute(calls), broker=broker)
    await orch.cycle_symbol("EURUSD")
    assert calls == []
    assert orch.scanner.snapshot()["records"][0]["reason_code"] == "loss_cooldown"

    orch2 = _make_orchestrator(_filled_execute(calls))
    orch2._entry_block_until["EURUSD"] = time.time() + 600
    await orch2.cycle_symbol("EURUSD")
    assert calls == []
    assert orch2.scanner.snapshot()["records"][0]["status"] == "blocked"
    assert orch2.scanner.snapshot()["records"][0]["reason_code"] == "reconciliation_pending"


@pytest.mark.asyncio
async def test_cycle_records_failed_broker_outcome_unknown_and_blocks():
    calls = []

    async def fake_execute(req):
        calls.append(req)
        raise BrokerOutcomeUnknownError("reconcile broker state before retry")

    orch = _make_orchestrator(fake_execute)
    await orch.cycle_symbol("EURUSD")
    rec = orch.scanner.snapshot()["records"][0]
    assert rec["status"] == "failed"
    assert rec["reason_code"] == "broker_outcome_unknown"
    assert "reconcile broker state" in rec["detail"]
    assert orch._entry_block_until.get("EURUSD", 0) > time.time()
    assert any(e[0] == "error" for e in orch.bus.events)


@pytest.mark.asyncio
async def test_cycle_records_failed_execution_error_and_reraises():
    async def fake_execute(req):
        raise RuntimeError("boom")

    orch = _make_orchestrator(fake_execute)
    with pytest.raises(RuntimeError, match="boom"):
        await orch.cycle_symbol("EURUSD")
    rec = orch.scanner.snapshot()["records"][0]
    assert rec["status"] == "failed"
    assert rec["reason_code"] == "execution_error"
    assert "RuntimeError: boom" in rec["detail"]


@pytest.mark.asyncio
async def test_cycle_records_failed_no_result_and_reconciliation_required():
    async def none_execute(req):
        return None

    orch = _make_orchestrator(none_execute)
    await orch.cycle_symbol("EURUSD")
    rec = orch.scanner.snapshot()["records"][0]
    assert rec["status"] == "failed" and rec["reason_code"] == "no_result"

    async def recon_execute(req):
        return OrderResult(ok=False, status=OrderStatus.PENDING, ticket=None, reconciliation_required=True, message="outcome pending")

    orch2 = _make_orchestrator(recon_execute)
    await orch2.cycle_symbol("EURUSD")
    rec2 = orch2.scanner.snapshot()["records"][0]
    assert rec2["status"] == "failed" and rec2["reason_code"] == "reconciliation_required"
    assert rec2["detail"] == "outcome pending"
    assert orch2._entry_block_until.get("EURUSD", 0) > time.time()


@pytest.mark.asyncio
async def test_cycle_records_direction_proba_with_ml_overlay():
    orch = _make_orchestrator(
        _filled_execute(ticket=900),
        signal_ml_overlay=True,
        ml_threshold=0.62,
    )
    orch.ml = object()
    await orch.cycle_symbol("EURUSD")
    rec = orch.scanner.snapshot()["records"][0]
    assert rec["status"] == "executed"
    assert rec["side"] == "BUY"
    assert rec["direction_proba"] == round(rec["proba"], 4)
    assert rec["threshold"] == 0.62

    orch_sell = _make_orchestrator(
        _filled_execute(ticket=901),
        strategy=_rejecting_strategy("ML_REJECT_SELL proba=0.800<0.620", proba=0.2),
        signal_ml_overlay=True,
    )
    orch_sell.ml = object()
    await orch_sell.cycle_symbol("EURUSD")
    rec_sell = orch_sell.scanner.snapshot()["records"][0]
    assert rec_sell["side"] == "SELL"
    assert rec_sell["direction_proba"] == 0.8  # 1 - proba pour un SELL


# --- Provider + route /api/scanner -----------------------------------------


def test_real_provider_scanner_snapshot_with_and_without_recorder():
    settings = Settings(_env_file=None)
    provider = RealTelemetryProvider(SimpleNamespace(broker=None), settings)
    empty = provider.get_scanner_snapshot(limit=50)
    assert empty["records"] == [] and empty["stats"]["scanned"] == 0

    recorder = ScanRecorder()
    recorder.record(symbol="EURUSD", status="rejected", reason_code="no_direction", detail="RULES_BUY")
    recorder.record(symbol="BTCUSD", status="blocked", reason_code="loss_cooldown", detail="cooldown 600s")
    recorder.record(symbol="XAUUSD", status="executed", reason_code="order_filled", side="SELL", ticket=42, volume=0.02, price=2650.5)
    orchestrator = SimpleNamespace(broker=None, scanner=recorder)
    provider2 = RealTelemetryProvider(orchestrator, settings)
    snap = provider2.get_scanner_snapshot(limit=2)
    assert snap["max_seq"] == 3
    assert [r["id"] for r in snap["records"]] == [3, 2]
    assert snap["stats"]["executed"] == 1

    # _safe_scanner_snapshot degrade proprement
    class BrokenProvider:
        def get_scanner_snapshot(self, limit=200):
            raise RuntimeError("boom")

    assert routes._safe_scanner_snapshot(BrokenProvider())["records"] == []
    assert routes._safe_scanner_snapshot(SimpleNamespace())["records"] == []
    assert routes._safe_scanner_snapshot(provider2, limit=1)["max_seq"] == 3


def test_api_scanner_route_filters_and_clamps(monkeypatch):
    recorder = ScanRecorder()
    recorder.record(symbol="EURUSDc", status="rejected", reason_code="no_direction")
    recorder.record(symbol="EURUSDc", status="executed", reason_code="order_filled", side="BUY", ticket=7, volume=0.01, price=1.085)
    recorder.record(symbol="BTCUSDc", status="blocked", reason_code="loss_cooldown")
    recorder.record(symbol="BTCUSDc", status="failed", reason_code="execution_error")
    provider = RealTelemetryProvider(SimpleNamespace(broker=None, scanner=recorder), Settings(_env_file=None))
    monkeypatch.setattr(routes, "_provider", provider)

    all_res = asyncio.run(routes.get_scanner(limit=200, status=None, symbol=None))
    assert len(all_res["records"]) == 4
    assert all_res["max_seq"] == 4
    assert all_res["filters"] == {"limit": 200, "status": None, "symbol": None}

    exe = asyncio.run(routes.get_scanner(limit=10, status="EXECUTED", symbol=None))
    assert len(exe["records"]) == 1 and exe["records"][0]["ticket"] == 7
    assert exe["filters"]["status"] == "executed"

    eur = asyncio.run(routes.get_scanner(limit=10, status=None, symbol="eur"))
    assert len(eur["records"]) == 2 and all(r["symbol"] == "EURUSDc" for r in eur["records"])
    assert eur["filters"]["symbol"] == "EUR"

    # limite bornee [1, 600] et filtres invalides ignores
    capped = asyncio.run(routes.get_scanner(limit=9999, status="bogus", symbol=""))
    assert capped["filters"]["limit"] == 600
    assert capped["filters"]["status"] is None
    assert len(capped["records"]) == 4

    tiny = asyncio.run(routes.get_scanner(limit=1, status=None, symbol=None))
    assert len(tiny["records"]) == 1
