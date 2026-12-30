"""Tests du filtre de cout relatif (spread vs ATR) et du journal de decisions (bot.log).

1. Filtre de cout relatif (``SIGNAL_MAX_SPREAD_ATR_PCT``) : strictement neutre tant
   qu'il vaut 0 (defaut, comportement live inchange) ; active, il refuse une entree
   dont le spread depasse N % de l'ATR(14) de la bougie evaluee et echoue ferme si
   l'ATR n'est pas exploitable.
2. Journal de decisions : une ligne INFO par symbole et par bougie (verdict
   deduplique) dans bot.log, pour lire directement pourquoi le bot n'entre pas.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.core.config import Settings
from src.core.models import OrderResult, OrderStatus, Signal, Side, SymbolSpec, Tick
from src.core.scanner import ScanRecorder, classify_strategy_reason
from src.data.features import build_features
from src.main import BotOrchestrator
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


class _Tick:
    bid = 1.0850
    ask = 1.08506  # spread = 6 points


def _m5(up: bool = True) -> pd.DataFrame:
    """Serie synthetique deterministe produisant un BUY (ou SELL) avec ATR exploitable."""
    sign = 1.0 if up else -1.0
    close = [1.10 + sign * i * 0.0002 for i in range(60)]
    base = close[-1]
    close += [base - sign * i * 0.0006 for i in range(1, 5)]
    arr = np.array(close)
    return pd.DataFrame(
        {
            "time": pd.date_range("2026-01-01", periods=len(arr), freq="5min", tz="UTC"),
            "open": arr,
            "high": arr + 0.0002,
            "low": arr - 0.0002,
            "close": arr,
            "tick_volume": 100,
        }
    )


def _engine(**overrides) -> StrategyEngine:
    return StrategyEngine(Settings(_env_file=None, signal_engine_mode="RULES", **overrides), None)


def _spread_cost_pct(df: pd.DataFrame, spread_pts: float = 6.0) -> float:
    """Cout relatif (%) du spread par rapport a l'ATR de la derniere bougie cloturee."""
    f = build_features(df.iloc[:-1])
    atr = float(f["atr_14"].iloc[-1])
    return 100.0 * spread_pts / (atr / EUR.point)


# --- Filtre de cout relatif ---------------------------------------------------


def test_cost_filter_is_neutral_by_default():
    assert Settings(_env_file=None).signal_max_spread_atr_pct == 0.0
    engine = _engine(signal_max_spread_atr_pct=0.0)
    assert engine._cost_reject(6, 0.0001, EUR) is None
    assert engine._cost_reject(6, None, EUR) is None  # desactive : jamais de rejet, meme sans ATR

    buy = engine.evaluate("EURUSD", _m5(True), _Tick(), EUR)
    assert buy.side is Side.BUY
    assert "spread_cost" not in buy.reason


def test_cost_filter_rejects_entry_when_spread_eats_atr():
    df = _m5(True)
    pct = _spread_cost_pct(df)
    assert 5.0 < pct < 100.0  # ordre de grandeur realiste pour la serie de test

    # Seuil au-dessus du cout observe : l'entree passe.
    allowed = _engine(signal_max_spread_atr_pct=pct + 5.0).evaluate("EURUSD", df, _Tick(), EUR)
    assert allowed.side is Side.BUY
    assert "spread_cost" not in allowed.reason

    # Seuil sous le cout observe : l'entree est refusee, proprement (sans stops).
    blocked = _engine(signal_max_spread_atr_pct=pct - 5.0).evaluate("EURUSD", df, _Tick(), EUR)
    assert blocked.side is None
    assert "spread_cost_too_high" in blocked.reason
    assert f">{pct - 5.0:.1f}%" in blocked.reason
    assert blocked.stop_loss_points is None and blocked.take_profit_points is None
    assert blocked.entry_price is None
    # Le motif est classable par le scanner/dashboard.
    assert classify_strategy_reason(blocked.reason) == "spread_cost_too_high"


def test_cost_filter_fails_closed_without_atr():
    engine = _engine(signal_max_spread_atr_pct=15.0)
    assert engine._cost_reject(6, None, EUR) == "spread_cost_unavailable"
    assert engine._cost_reject(6, float("nan"), EUR) == "spread_cost_unavailable"
    assert engine._cost_reject(6, 0.0, EUR) == "spread_cost_unavailable"
    assert engine._cost_reject(6, -0.001, EUR) == "spread_cost_unavailable"
    assert engine._cost_reject(6, 0.0005, None) == "spread_cost_unavailable"  # spec absente
    # Un spread nul passe toujours une fois l'ATR valide.
    assert engine._cost_reject(0, 0.0005, EUR) is None


def test_cost_filter_bounds_validation():
    assert Settings(_env_file=None, signal_max_spread_atr_pct=15).signal_max_spread_atr_pct == 15.0
    assert Settings(_env_file=None, signal_max_spread_atr_pct=100).signal_max_spread_atr_pct == 100.0
    with pytest.raises(ValueError):
        Settings(_env_file=None, signal_max_spread_atr_pct=-0.1)
    with pytest.raises(ValueError):
        Settings(_env_file=None, signal_max_spread_atr_pct=100.1)


def test_cost_filter_runs_after_regime_filters():
    df = _m5(True)
    pct = _spread_cost_pct(df)
    blocked = _engine(signal_adx_min=95, signal_max_spread_atr_pct=max(0.1, pct - 5.0)).evaluate(
        "EURUSD", df, _Tick(), EUR
    )
    assert blocked.side is None
    assert "adx_below_min" in blocked.reason
    assert "spread_cost" not in blocked.reason


def test_scanner_maps_cost_rejections_to_codes():
    assert classify_strategy_reason("rsi=57.0 spread=6pts mode=RULES RULES_BUY spread_cost_too_high 24.7%>15.0%") == "spread_cost_too_high"
    assert classify_strategy_reason("rsi=57.0 RULES_BUY spread_cost_unavailable") == "spread_cost_too_high"
    # Les codes preexistants ne bougent pas.
    assert classify_strategy_reason("spread_too_high 900>700") == "spread_too_high"


# --- Journal de decisions (bot.log) -------------------------------------------


def _orch_for_log(timeframe: str = "M5") -> BotOrchestrator:
    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = Settings(_env_file=None, timeframe=timeframe, signal_engine_mode="RULES")
    orch.scanner = ScanRecorder()
    return orch


def _rejected_signal(reason: str = "rsi=55.0 spread=6pts mode=RULES adx_below_min 12.0<20.0") -> SimpleNamespace:
    return SimpleNamespace(side=None, proba=0.5, confidence=0.22, reason=reason, spread_points=6)


def _decision_lines(caplog) -> list[str]:
    return [m for m in caplog.messages if m.startswith("decision ")]


def test_decision_log_writes_one_line_per_symbol_and_bar(caplog):
    orch = _orch_for_log()
    sig = _rejected_signal()
    base_ts = 1798641600.0  # multiple de 300 s (bucket de bougie M5)

    with caplog.at_level(logging.INFO, logger="src.main"):
        orch._record_scan("EURUSD", sig, status="rejected", reason_code="adx_below_min", ts=base_ts)
        lines = _decision_lines(caplog)
        assert len(lines) == 1
        line = lines[0]
        assert line.startswith("decision EURUSD status=rejected reason=adx_below_min side=- spread=6pts conf=0.22 detail=rsi=55.0")

        # Meme bougie, meme verdict 2 s plus tard (le cycle reevalue toutes les ~5 s) : rien de plus.
        orch._record_scan("EURUSD", sig, status="rejected", reason_code="adx_below_min", ts=base_ts + 2.0)
        assert len(_decision_lines(caplog)) == 1

        # Nouvelle bougie M5 : nouvelle ligne.
        orch._record_scan("EURUSD", sig, status="rejected", reason_code="adx_below_min", ts=base_ts + 300.0)
        assert len(_decision_lines(caplog)) == 2

        # Changement de verdict dans la meme bougie : nouvelle ligne.
        orch._record_scan("EURUSD", sig, status="blocked", reason_code="loss_cooldown", ts=base_ts + 301.0)
        assert len(_decision_lines(caplog)) == 3
        assert "reason=loss_cooldown" in _decision_lines(caplog)[-1]

        # Autre symbole : sa propre ligne.
        orch._record_scan("GBPUSD", sig, status="rejected", reason_code="adx_below_min", ts=base_ts + 301.0)
        lines = _decision_lines(caplog)
        assert len(lines) == 4
        assert lines[-1].startswith("decision GBPUSD status=rejected")


def test_decision_log_uses_configured_timeframe_bucket():
    orch = _orch_for_log(timeframe="M1")
    assert orch._decision_bar_bucket(1798641600.0) == 1798641600 // 60
    orch = _orch_for_log(timeframe="M5")
    assert orch._decision_bar_bucket(1798641600.0) == 1798641600 // 300
    # Instant aligne sur une bougie : le bucket reste stable pendant toute la bougie.
    assert orch._decision_bar_bucket(900.0) == orch._decision_bar_bucket(900.0 + 299.0)
    assert orch._decision_bar_bucket(900.0 + 300.0) == orch._decision_bar_bucket(900.0) + 1


def test_decision_log_includes_side_and_detail_sanitized(caplog):
    orch = _orch_for_log()
    sig = SimpleNamespace(side=Side.SELL, proba=0.4, confidence=0.31, reason="rsi=41.0  RULES_SELL\nrr_below_min 0.90<1.00", spread_points=9)
    with caplog.at_level(logging.INFO, logger="src.main"):
        orch._record_scan("EURUSD", sig, status="rejected", reason_code="rr_below_min", ts=1798641600.0)
        lines = _decision_lines(caplog)
        assert len(lines) == 1
        assert "side=SELL" in lines[0]
        assert "spread=9pts" in lines[0]
        # Le detail est normalise sur une seule ligne.
        assert "\n" not in lines[0]
        assert "detail=rsi=41.0 RULES_SELL rr_below_min 0.90<1.00" in lines[0]


# --- Integration cycle_symbol : la decision finit dans le journal --------------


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
    async def spec(self, symbol):
        return EUR

    async def tick(self, symbol):
        return Tick(symbol=symbol, bid=1.0850, ask=1.08506, time=1_700_000_000, point=0.00001)

    async def rates(self, symbol, count=300):
        return _m5(True)


@pytest.mark.asyncio
async def test_cycle_symbol_logs_rejected_decision_once_per_bar(caplog):
    settings = Settings(_env_file=None, signal_engine_mode="RULES", signal_max_spread_atr_pct=0.0)
    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.state = _State()
    orch.bus = _Bus()
    orch.broker = _Broker()
    orch.strategy = SimpleNamespace(
        evaluate=lambda symbol, df, tick, spec: Signal(
            symbol=symbol, side=None, confidence=0.1, proba=0.5, reason="rsi=50.0 spread=6pts mode=RULES adx_below_min 12.0<20.0", spread_points=6
        )
    )
    orch._rates_cache = {}

    # On fige l'horloge du bucket pour que les deux cycles tombent dans la meme bougie.
    fixed_ts = 1798641601.0
    orch._decision_bar_bucket = lambda now_ts: int(fixed_ts // 300)

    with caplog.at_level(logging.INFO, logger="src.main"):
        await orch.cycle_symbol("EURUSD")
        await orch.cycle_symbol("EURUSD")

    lines = _decision_lines(caplog)
    assert len(lines) == 1
    assert lines[0].startswith("decision EURUSD status=rejected reason=adx_below_min")
    # Le scanner enregistre bien les deux evaluations, le journal en resume une par bougie.
    assert orch.scanner.stats()["scanned"] == 2


@pytest.mark.asyncio
async def test_cycle_symbol_logs_executed_decision(caplog):
    async def fake_execute(req):
        return OrderResult(ok=True, status=OrderStatus.FILLED, ticket=777, volume=0.01, filled_volume=0.01, price=1.0851)

    settings = Settings(
        _env_file=None,
        signal_engine_mode="RULES",
        signal_rsi_buy_max=100.0,
        signal_closed_bar_only=True,
        magic_number=20261211,
    )
    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.state = _State()
    orch.bus = _Bus()
    orch.broker = _Broker()
    orch.risk = RiskManager(settings, state_path=None)
    orch.strategy = StrategyEngine(settings, None, orch.risk)
    orch._rates_cache = {}
    orch._last_entry_bar = {}
    orch._entry_block_until = {}
    orch._cooldown_until = {}
    orch._cooldown_last_sync = 0.0
    orch._cooldown_until = {}
    orch.execute = fake_execute
    orch._refresh_loss_cooldowns = lambda *a, **k: _noop()

    with caplog.at_level(logging.INFO, logger="src.main"):
        await orch.cycle_symbol("EURUSD")

    lines = _decision_lines(caplog)
    assert len(lines) == 1
    assert "DECISION" not in lines[0]
    assert "status=executed reason=order_filled side=BUY" in lines[0]


async def _noop():
    return None
