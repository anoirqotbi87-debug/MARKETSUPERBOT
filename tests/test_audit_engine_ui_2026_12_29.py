"""Audit moteur/UI du 2026-12-29 : cloture de bougie, RR, cooldown, reconciliation,
kill-switch persiste, watchdog, sante API, session locale, schema niveaux."""

import asyncio
import json
import logging
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from src.agents.agents import HealthWatchdogAgent
from src.api import routes
from src.api.routes import RealTelemetryProvider
from src.api.schemas import BotConfigPayload, ModifyLevelsRequest
from src.brokers.mt5_exness.bridge import BrokerOutcomeUnknownError
from src.core.config import Settings
from src.core.models import AccountState, OrderResult, OrderStatus, Position, Side, SymbolSpec, Tick, TradeMode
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


def demo_account(equity: float = 1000.0) -> AccountState:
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


def _uptrend_df(rows: int = 200) -> pd.DataFrame:
    x = np.arange(rows)
    close = 1.0850 + x * 0.0003 + np.sin(x) * 0.001
    idx = pd.date_range("2026-01-01", periods=rows, freq="5min", tz="UTC")
    return pd.DataFrame({"time": idx, "open": close, "high": close + 0.001, "low": close - 0.001, "close": close, "tick_volume": 100})


def _eur_tick(time_value: int = 1_700_000_000) -> Tick:
    return Tick(symbol="EURUSD", bid=1.0850, ask=1.08505, time=time_value, point=0.00001)


# --- Moteur de signal : cloture de bougie + ratio risque/rendement -----------


def test_closed_bar_ignores_forming_candle_repaint():
    df = _uptrend_df(200)
    crash = pd.DataFrame(
        {
            "time": [df["time"].iloc[-1] + pd.Timedelta(minutes=5)],
            "open": [float(df["close"].iloc[-1])],
            "high": [float(df["close"].iloc[-1]) + 0.001],
            "low": [0.5],
            "close": [0.6],
            "tick_volume": [100],
        }
    )
    spiked = pd.concat([df, crash], ignore_index=True)
    settings = Settings(_env_file=None, signal_engine_mode="RULES", signal_rsi_buy_max=100.0)
    eng = StrategyEngine(settings, None)
    sig_closed = eng.evaluate("EURUSD", spiked, _eur_tick(), EUR)
    assert sig_closed.side == Side.BUY

    settings_forming = Settings(
        _env_file=None, signal_engine_mode="RULES", signal_rsi_buy_max=100.0, signal_closed_bar_only=False
    )
    sig_forming = StrategyEngine(settings_forming, None).evaluate("EURUSD", spiked, _eur_tick(), EUR)
    assert sig_forming.side != Side.BUY


def test_signal_rr_floor_rejects_low_reward_risk():
    df = _uptrend_df(200)
    settings = Settings(
        _env_file=None,
        signal_engine_mode="RULES",
        signal_rsi_buy_max=100.0,
        signal_atr_sl_mult=1.5,
        signal_atr_tp_mult=0.5,
        signal_min_rr=1.0,
    )
    sig = StrategyEngine(settings, None).evaluate("EURUSD", df, _eur_tick(), EUR)
    assert sig.side is None
    assert "rr_below_min" in sig.reason

    settings_ok = Settings(
        _env_file=None,
        signal_engine_mode="ATR_HYBRID",
        signal_rsi_buy_max=100.0,
        signal_atr_sl_mult=1.5,
        signal_atr_tp_mult=3.0,
        signal_min_rr=1.0,
    )
    sig_ok = StrategyEngine(settings_ok, None).evaluate("EURUSD", df, _eur_tick(), EUR)
    assert sig_ok.side == Side.BUY
    assert sig_ok.take_profit_points >= sig_ok.stop_loss_points


def test_signal_engine_receives_risk_manager_kill():
    settings = Settings(_env_file=None, signal_engine_mode="RULES", signal_rsi_buy_max=100.0)
    risk = RiskManager(settings, state_path=None)
    risk.activate_kill()
    eng = StrategyEngine(settings, None, risk)
    sig = eng.evaluate("EURUSD", _uptrend_df(), _eur_tick(), EUR)
    assert sig.side is None
    assert sig.reason == "kill_switch_active"


# --- RiskManager : persistance kill + normalisation symboles -----------------


def test_kill_switch_persisted_and_restored_across_instances(tmp_path):
    path = tmp_path / "risk.json"
    settings = Settings(_env_file=None, risk_state_path=str(path))
    account = demo_account()
    first = RiskManager(settings, state_path=str(path))
    first.update_day(account)
    first.activate_kill()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_switch"] is True

    restored = RiskManager(settings, state_path=str(path))
    assert restored.kill_switch is True

    restored.update_day(account)
    restored.deactivate_kill()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_switch"] is False

    third = RiskManager(settings, state_path=str(path))
    assert third.kill_switch is False


def test_legacy_risk_state_without_kill_field_is_valid(tmp_path):
    path = tmp_path / "risk.json"
    account = demo_account()
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "account": RiskManager._account_key(account),
                "date": "2026-12-29",
                "day_start_equity": 1000.0,
                "peak_equity": 1000.0,
            }
        ),
        encoding="utf-8",
    )
    manager = RiskManager(Settings(_env_file=None), state_path=str(path))
    assert manager._state_error is False
    assert manager.kill_switch is False


def test_non_boolean_kill_switch_in_state_marks_state_error(tmp_path):
    path = tmp_path / "risk.json"
    account = demo_account()
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "account": RiskManager._account_key(account),
                "date": "2026-12-29",
                "day_start_equity": 1000.0,
                "peak_equity": 1000.0,
                "kill_switch": "yes",
            }
        ),
        encoding="utf-8",
    )
    manager = RiskManager(Settings(_env_file=None), state_path=str(path))
    assert manager._state_error is True


def test_symbol_key_normalizes_suffix_without_collapsing_distinct_symbols():
    assert RiskManager._symbol_key("EURUSDc") == "EURUSD"
    assert RiskManager._symbol_key("EURUSDm") == "EURUSD"
    assert RiskManager._symbol_key("US30c") == "US30"
    assert RiskManager._symbol_key("US300") == "US300"
    assert RiskManager._symbol_key("US30c") != RiskManager._symbol_key("US300c")


@pytest.mark.asyncio
async def test_same_symbol_limit_matches_broker_suffix_variants():
    settings = Settings(
        _env_file=None,
        symbols="EURUSD,GBPUSD",
        max_open_positions_auto=True,
        max_positions_per_symbol=1,
        max_total_lots=1.0,
    )
    manager = RiskManager(settings, state_path=None)
    existing = [Position(ticket=1, symbol="EURUSDc", side="BUY", volume=0.01, price_open=1.0)]
    from src.core.models import OrderRequest

    decision = await manager.evaluate_order(
        OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150, take_profit_points=300, entry_price=1.085),
        EUR,
        demo_account(),
        existing,
        margin_estimate=1.0,
        spread_points=0,
    )
    assert decision.allowed is False
    assert decision.reasons == ["max_positions_per_symbol"]


# --- Orchestrateur : une entree par bougie, cooldown, reconciliation ---------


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


def _make_orchestrator(monkeypatch, execute_fn, broker=None, **overrides):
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
    orch.strategy = StrategyEngine(settings, None, orch.risk)
    orch._rates_cache = {}
    orch._last_entry_bar = {}
    orch._entry_block_until = {}
    orch._cooldown_until = {}
    orch._cooldown_last_sync = 0.0
    orch.execute = execute_fn
    return orch


@pytest.mark.asyncio
async def test_one_entry_per_symbol_per_bar_blocks_second_attempt():
    calls = []

    async def fake_execute(req):
        calls.append(req)
        return OrderResult(ok=True, status=OrderStatus.FILLED, ticket=10, volume=0.01, filled_volume=0.01)

    orch = _make_orchestrator(None, fake_execute)
    await orch.cycle_symbol("EURUSD")
    await orch.cycle_symbol("EURUSD")
    assert len(calls) == 1

    # Une nouvelle bougie (temps decale) autorise une nouvelle entree.
    orch.broker.df = _uptrend_df(200)
    orch.broker.df["time"] = orch.broker.df["time"] + pd.Timedelta(minutes=10)
    orch._rates_cache = {}
    await orch.cycle_symbol("EURUSD")
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_loss_cooldown_blocks_entries_after_losing_bot_deal():
    calls = []
    now = int(time.time())

    async def fake_execute(req):
        calls.append(req)
        return OrderResult(ok=True, status=OrderStatus.FILLED, ticket=11, volume=0.01, filled_volume=0.01)

    broker = _Broker(_uptrend_df(200), tick_time=now + 60)
    broker.deals = [
        {"entry": 1, "magic": MAGIC, "profit": -2.5, "time": now, "symbol": "EURUSDc", "ticket": 77},
        {"entry": 1, "magic": 999, "profit": -50.0, "time": now, "symbol": "GBPUSDc", "ticket": 78},
    ]
    orch = _make_orchestrator(None, fake_execute, broker=broker)
    await orch.cycle_symbol("EURUSD")
    assert calls == []
    assert orch._cooldown_until.get("EURUSD", 0) > time.time()

    # Un deal perdant trop ancien n'impose plus de cooldown.
    broker2 = _Broker(_uptrend_df(200), tick_time=now + 60)
    broker2.deals = [{"entry": "OUT", "magic": MAGIC, "profit": -2.5, "time": now - 2000, "symbol": "EURUSD", "ticket": 79}]
    orch2 = _make_orchestrator(None, fake_execute, broker=broker2)
    await orch2.cycle_symbol("EURUSD")
    assert len(calls) == 1

    # Un deal gagnant ne declenche pas de cooldown.
    broker3 = _Broker(_uptrend_df(200), tick_time=now + 60)
    broker3.deals = [{"entry": 1, "magic": MAGIC, "profit": 3.0, "time": now, "symbol": "EURUSD", "ticket": 80}]
    orch3 = _make_orchestrator(None, fake_execute, broker=broker3)
    await orch3.cycle_symbol("EURUSD")
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_broker_outcome_unknown_blocks_symbol_entries_for_window():
    calls = []

    async def fake_execute(req):
        calls.append(req)
        raise BrokerOutcomeUnknownError("reconcile broker state before retry")

    orch = _make_orchestrator(None, fake_execute)
    await orch.cycle_symbol("EURUSD")
    assert len(calls) == 1
    assert orch._entry_block_until.get("EURUSD", 0) > time.time()

    await orch.cycle_symbol("EURUSD")
    assert len(calls) == 1
    errors = [e for e in orch.bus.events if e[0] == "error"]
    assert errors, "l'erreur broker doit etre publiee sur le bus"


@pytest.mark.asyncio
async def test_reconciliation_required_result_blocks_symbol_entries():
    calls = []

    async def fake_execute(req):
        calls.append(req)
        return OrderResult(ok=False, status=OrderStatus.PENDING, ticket=None, reconciliation_required=True)

    orch = _make_orchestrator(None, fake_execute)
    await orch.cycle_symbol("EURUSD")
    await orch.cycle_symbol("EURUSD")
    assert len(calls) == 1
    assert "EURUSD" in orch._entry_block_until


def test_sync_kill_from_state_never_deactivates_risk_kill():
    settings = Settings(_env_file=None)
    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.risk = RiskManager(settings, state_path=None)
    orch.risk.activate_kill()
    orch.state = SimpleNamespace(snapshot=lambda: {"kill_switch": False})
    orch.sync_kill_from_state()
    assert orch.risk.kill_switch is True


# --- Watchdog : plus de spam, pas d'alerte ticks en pause/kill ----------------

@pytest.mark.asyncio
async def test_watchdog_logs_kill_transition_once_and_ignores_frozen_ticks(caplog):
    state = SimpleNamespace(
        snapshot=lambda: {
            "kill_switch": True,
            "running": False,
            "paused": True,
            "ticks": {"EURUSD": {"_ts": time.time() - 9999}},
        }
    )
    bus = _Bus()
    agent = HealthWatchdogAgent(state, bus, interval=0.01)
    with caplog.at_level(logging.WARNING, logger="src.agents.agents"):
        task = asyncio.create_task(agent.run())
        await asyncio.sleep(0.06)
        agent.stop()
        await task
    kill_logs = [r for r in caplog.records if "kill_switch active" in r.getMessage()]
    stale_logs = [r for r in caplog.records if "stale ticks" in r.getMessage()]
    assert len(kill_logs) == 1
    assert stale_logs == []
    assert not any(topic == "health.stale" for topic, _ in bus.events)


# --- API : sante, session locale, config, schema ------------------------------


def _make_provider(settings, state, risk):
    provider = object.__new__(RealTelemetryProvider)
    provider._settings = settings
    provider._suffix = "c"
    provider._logs = []
    provider._notify = lambda *args, **kwargs: None
    provider._orchestrator = SimpleNamespace(
        state=state,
        risk=risk,
        broker=SimpleNamespace(last_ping_ms=12),
        agents=[],
    )
    return provider


def test_control_kill_switch_deactivate_keeps_bot_paused_and_audits():
    settings = Settings(_env_file=None, magic_number=MAGIC)
    data = {"connected": True, "running": True, "paused": False, "kill_switch": False}
    state = SimpleNamespace(snapshot=lambda: dict(data), update=lambda **kw: data.update(kw))
    risk = RiskManager(settings, state_path=None)
    provider = _make_provider(settings, state, risk)
    provider._add_log = lambda level, source, message, metadata=None: provider._logs.append((level.value, source, message))

    asyncio.run(provider.control_kill_switch(True))
    assert data["kill_switch"] is True and data["running"] is False and data["paused"] is True
    assert risk.kill_switch is True

    asyncio.run(provider.control_kill_switch(False))
    assert data["kill_switch"] is False
    assert data["running"] is False
    assert data["paused"] is True
    assert risk.kill_switch is False
    messages = [m for _, _, m in provider._logs]
    assert any("activé" in m for m in messages)
    assert any("Start requis" in m for m in messages)


def test_tick_lag_neutralized_when_bot_not_actively_trading():
    settings = Settings(_env_file=None, magic_number=MAGIC)
    data = {
        "connected": True,
        "running": False,
        "paused": True,
        "kill_switch": False,
        "ticks": {"EURUSD": {"_ts": time.time() - 500}},
    }
    state = SimpleNamespace(snapshot=lambda: dict(data), update=lambda **kw: data.update(kw))
    risk = RiskManager(settings, state_path=None)
    provider = _make_provider(settings, state, risk)
    assert provider.get_system_health().tick_lag_ms == 0

    data.update({"running": True, "paused": False})
    assert provider.get_system_health().tick_lag_ms > 1000

    data.update({"kill_switch": True})
    assert provider.get_system_health().tick_lag_ms == 0


def test_provider_config_exposes_bot_magic_number():
    settings = Settings(_env_file=None, magic_number=424242)
    state = SimpleNamespace(snapshot=lambda: {})
    risk = RiskManager(settings, state_path=None)
    provider = _make_provider(settings, state, risk)
    provider._orchestrator.broker = SimpleNamespace(last_ping_ms=0)
    config = provider.get_config()
    assert config.magic_number == 424242


def test_modify_levels_request_rejects_non_finite_and_out_of_range():
    base = dict(ticket=1, request_id="r-1", symbol="EURUSDc", sl=1.08, tp=1.09, client_timestamp="2026-12-29T00:00:00Z")
    with pytest.raises(ValidationError):
        ModifyLevelsRequest(**{**base, "sl": float("inf")})
    with pytest.raises(ValidationError):
        ModifyLevelsRequest(**{**base, "tp": float("nan")})
    with pytest.raises(ValidationError):
        ModifyLevelsRequest(**{**base, "ticket": -1})
    with pytest.raises(ValidationError):
        ModifyLevelsRequest(**{**base, "request_id": "x" * 200})
    with pytest.raises(ValidationError):
        ModifyLevelsRequest(**{**base, "symbol": ""})
    with pytest.raises(ValidationError):
        BotConfigPayload(magic_number=0)


def test_local_session_sets_no_store_cache_headers(monkeypatch):
    from fastapi.testclient import TestClient

    token = "local-session-cache-test-" + "y" * 32
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    monkeypatch.setenv("API_HOST", "127.0.0.1")
    monkeypatch.setenv("API_ACCESS_TOKEN", token)
    from src.core.config import get_settings

    get_settings.cache_clear()
    try:
        from src.api.app import app

        with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50127)) as client:
            res = client.get("/api/local-session", headers={"X-MSB-Client": "dashboard"})
            assert res.status_code == 200
            assert res.json() == {"token": token}
            assert res.headers.get("cache-control") == "no-store"
            assert res.headers.get("pragma") == "no-cache"
    finally:
        get_settings.cache_clear()


# --- Reset administratif des ancres de risque (kill-switch) ------------------


def test_reset_anchors_rebases_counters_persists_and_survives_restore(tmp_path):
    path = tmp_path / "risk.json"
    settings = Settings(_env_file=None, risk_state_path=str(path))
    risk = RiskManager(settings, state_path=str(path))
    risk.update_day(demo_account(1000.0))
    risk.update_day(demo_account(800.0))
    risk.activate_kill()
    assert risk.kill_switch is True

    out = risk.reset_anchors(demo_account(700.0), clear_kill=True)
    assert out["day_start_equity"] == 700.0
    assert out["peak_equity"] == 700.0
    assert out["kill_switch"] is False
    assert risk.kill_switch is False

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["day_start_equity"] == 700.0
    assert payload["peak_equity"] == 700.0
    assert payload["kill_switch"] is False

    # La sauvegarde suivante ne doit pas restaurer les anciennes ancres.
    risk.update_day(demo_account(705.0))
    assert risk.day_start_equity == 700.0
    assert risk.peak_equity == 705.0

    restored = RiskManager(settings, state_path=str(path))
    assert restored.kill_switch is False
    restored.update_day(demo_account(705.0))
    assert restored.day_start_equity == 700.0
    assert restored.peak_equity == 705.0


def test_reset_anchors_rejects_invalid_equity_and_can_keep_kill():
    settings = Settings(_env_file=None)
    risk = RiskManager(settings, state_path=None)
    with pytest.raises(ValueError):
        risk.reset_anchors(demo_account(0.0))
    risk.update_day(demo_account(500.0))
    risk.activate_kill()
    out = risk.reset_anchors(demo_account(480.0), clear_kill=False)
    assert out["day_start_equity"] == 480.0
    assert out["peak_equity"] == 480.0
    assert out["kill_switch"] is True
    assert risk.kill_switch is True


def test_control_reset_risk_rebases_anchors_and_keeps_bot_paused():
    settings = Settings(_env_file=None, magic_number=MAGIC)
    data = {"connected": True, "running": False, "paused": True, "kill_switch": True}
    state = SimpleNamespace(snapshot=lambda: dict(data), update=lambda **kw: data.update(kw))
    risk = RiskManager(settings, state_path=None)
    risk.update_day(demo_account(900.0))
    risk.update_day(demo_account(600.0))
    risk.activate_kill()
    provider = _make_provider(settings, state, risk)
    provider._add_log = lambda level, source, message, metadata=None: provider._logs.append((level.value, source, message))
    provider.get_system_health = lambda: SimpleNamespace(model_dump=lambda mode="json": {"kill_switch": data["kill_switch"]})
    provider.get_account_snapshot = lambda: SimpleNamespace(model_dump=lambda mode="json": {})

    async def _account():
        return demo_account(650.0)

    provider._orchestrator.broker.account = _account
    res = asyncio.run(provider.control_reset_risk(clear_kill=True))
    assert res["ok"] is True
    assert res["kill_switch"] is False
    assert res["anchors"]["day_start_equity"] == 650.0
    assert res["anchors"]["peak_equity"] == 650.0
    assert risk.kill_switch is False
    assert risk.day_start_equity == 650.0
    assert risk.peak_equity == 650.0
    assert data["kill_switch"] is False
    assert data["running"] is False
    assert data["paused"] is True
    messages = [m for _, _, m in provider._logs]
    assert any("Ancres de risque réinitialisées" in m for m in messages)
    assert any("Start requis" in m for m in messages)


# --- Reset cible du compteur SL consecutifs (provider) ------------------------


def test_control_reset_consecutive_losses_clears_gate_without_kill_or_resume():
    settings = Settings(_env_file=None, magic_number=MAGIC)
    data = {"connected": True, "running": True, "paused": True, "kill_switch": False}
    state = SimpleNamespace(snapshot=lambda: dict(data), update=lambda **kw: data.update(kw))
    risk = RiskManager(settings, state_path=None)
    risk.update_day(demo_account(1000.0))
    risk.update_bot_day(-60.0, consecutive_losses=6)
    risk.bot_loss_gate = True
    provider = _make_provider(settings, state, risk)
    provider._add_log = lambda level, source, message, metadata=None: provider._logs.append((level.value, source, message))
    provider.get_system_health = lambda: SimpleNamespace(model_dump=lambda mode="json": {"kill_switch": data["kill_switch"]})
    provider.get_account_snapshot = lambda: SimpleNamespace(model_dump=lambda mode="json": {})

    res = asyncio.run(provider.control_reset_consecutive_losses())

    assert res["ok"] is True
    assert res["bot_consecutive_losses"] == 0
    assert res["bot_loss_gate"] is False
    assert res["bot_consec_reset_ts"] > 0
    assert res["kill_switch"] is False
    assert risk.bot_consecutive_losses == 0
    assert risk.bot_loss_gate is False
    assert risk.bot_guard_verdict() is None
    assert risk.kill_switch is False
    # Le reset ne relance ni ne met en pause de lui-meme : Start reste explicite.
    assert data == {"connected": True, "running": True, "paused": True, "kill_switch": False}
    messages = [m for _, _, m in provider._logs]
    assert any("SL consécutifs" in m or "SL consecutifs" in m for m in messages)


def test_account_snapshot_normalizes_empty_currency_to_usd():
    settings = Settings(_env_file=None, magic_number=MAGIC)
    data = {
        "account": {"currency": "", "equity": 100.0, "balance": 100.0, "margin": 0.0, "login": 123, "server": "srv"},
        "positions": [],
        "ticks": {},
    }
    state = SimpleNamespace(snapshot=lambda: dict(data), update=lambda **kw: None)
    risk = RiskManager(settings, state_path=None)
    provider = _make_provider(settings, state, risk)
    assert provider.get_account_snapshot().currency == "USD"
    data["account"]["currency"] = "   "
    assert provider.get_account_snapshot().currency == "USD"


@pytest.mark.asyncio
async def test_loss_cooldown_block_log_is_throttled_per_symbol_and_cooldown(caplog):
    calls = []
    now = int(time.time())

    async def fake_execute(req):
        calls.append(req)
        return OrderResult(ok=True, status=OrderStatus.FILLED, ticket=12, volume=0.01, filled_volume=0.01)

    broker = _Broker(_uptrend_df(200), tick_time=now + 60)
    broker.deals = [
        {"entry": 1, "magic": MAGIC, "profit": -2.5, "time": now, "symbol": "EURUSDc", "ticket": 77},
    ]
    orch = _make_orchestrator(None, fake_execute, broker=broker)
    caplog.set_level(logging.INFO)

    def blocked_logs() -> list[str]:
        return [r.message for r in caplog.records if "bloquee: cooldown apres perte" in r.message]

    await orch.cycle_symbol("EURUSD")
    assert calls == []
    assert len(blocked_logs()) == 1

    # Meme cooldown au cycle suivant : pas de nouvelle ligne de log.
    await orch.cycle_symbol("EURUSD")
    assert len(blocked_logs()) == 1

    # Nouveau cooldown (echeance differente) : une nouvelle ligne est emise.
    orch._cooldown_until["EURUSD"] = orch._cooldown_until["EURUSD"] + 120
    orch._cooldown_last_sync = time.time()
    await orch.cycle_symbol("EURUSD")
    assert calls == []
    assert len(blocked_logs()) == 2
