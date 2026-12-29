"""Tests des filtres de regime optionnels (H1, ADX, session).

Objectif : garantir (1) que les filtres sont strictement neutres tant que la
configuration ne les active pas — le comportement live par defaut ne bouge donc
pas — et (2) qu'une fois actives ils rejettent les signaux hors regime avec un
motif lisible par le scanner/dashboard.

Chiffres de justification (backtest 30/60/90 jours, cf. docs/AGENT_STATE.md) :
filtres actives l'esperance passe de -0.138R a ~0R par trade.
"""

import asyncio

import numpy as np
import pandas as pd
import pytest

from src.core.config import Settings
from src.core.models import Side, SymbolSpec
from src.core.scanner import classify_strategy_reason
from src.strategy.regime import adx_last, h1_trend_up, in_session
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
    ask = 1.08506


def _m5(up: bool = True) -> pd.DataFrame:
    """Serie synthetique deterministe : tendance + petite correction finale.

    Produit un BUY (EMA12>EMA26, RSI ~57) ou un SELL symetrique, avec un ADX
    eleve (~87) : les tests ADX utilisent donc un seuil au-dessus de cette valeur.
    """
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


def _h1(up: bool = True) -> pd.DataFrame:
    """120 bougies H1 terminees bien avant la serie M5 de reference."""
    close = np.linspace(1.10, 1.20, 120) if up else np.linspace(1.20, 1.10, 120)
    return pd.DataFrame(
        {
            "time": pd.date_range("2025-12-20", periods=120, freq="1h", tz="UTC"),
            "open": close,
            "high": close + 0.0002,
            "low": close - 0.0002,
            "close": close,
        }
    )


def _engine(**overrides) -> StrategyEngine:
    return StrategyEngine(Settings(_env_file=None, signal_engine_mode="RULES", **overrides), None)


def test_filters_are_neutral_by_default():
    """Sans configuration explicite, aucun filtre ne s'applique ni ne bloque."""
    settings = Settings(_env_file=None)
    assert settings.signal_adx_min == 0.0
    assert settings.signal_h1_trend_filter is False
    assert (settings.signal_session_start_hour, settings.signal_session_end_hour) == (0, 24)

    engine = _engine()
    assert engine._regime_reject(Side.BUY, _m5(True).iloc[:-1], None) is None
    assert engine._regime_reject(Side.SELL, _m5(False).iloc[:-1], None) is None

    buy = engine.evaluate("EURUSD", _m5(True), _Tick(), EUR)
    sell = engine.evaluate("EURUSD", _m5(False), _Tick(), EUR)
    assert buy.side is Side.BUY
    assert sell.side is Side.SELL
    assert "adx" not in buy.reason and "h1_" not in buy.reason and "session" not in buy.reason


def test_adx_filter_blocks_flat_or_weak_trend():
    df = _m5(True)
    assert adx_last(df.iloc[:-1]) > 20

    blocked = _engine(signal_adx_min=90).evaluate("EURUSD", df, _Tick(), EUR)
    assert blocked.side is None
    assert "adx_below_min" in blocked.reason
    assert blocked.stop_loss_points is None and blocked.take_profit_points is None

    allowed = _engine(signal_adx_min=20).evaluate("EURUSD", df, _Tick(), EUR)
    assert allowed.side is Side.BUY
    assert "adx_below_min" not in allowed.reason


def test_h1_trend_filter_requires_alignment_and_fails_closed():
    """Le filtre H1 rejette le contre-tendance et refuse de trader sans donnees H1."""
    df_buy = _m5(True)
    df_sell = _m5(False)

    aligned = _engine(signal_h1_trend_filter=True).evaluate("EURUSD", df_buy, _Tick(), EUR, h1_df=_h1(True))
    assert aligned.side is Side.BUY

    conflict = _engine(signal_h1_trend_filter=True).evaluate("EURUSD", df_buy, _Tick(), EUR, h1_df=_h1(False))
    assert conflict.side is None
    assert "h1_trend_conflict" in conflict.reason

    conflict_sell = _engine(signal_h1_trend_filter=True).evaluate("EURUSD", df_sell, _Tick(), EUR, h1_df=_h1(True))
    assert conflict_sell.side is None
    assert "h1_trend_conflict" in conflict_sell.reason

    # Fail-closed : filtre demande mais flux H1 absent -> aucune entree.
    missing = _engine(signal_h1_trend_filter=True).evaluate("EURUSD", df_buy, _Tick(), EUR, h1_df=None)
    assert missing.side is None
    assert "h1_unavailable" in missing.reason


def test_session_filter_limits_entry_hours():
    """La derniere bougie M5 de la serie de test est a 05:20 (heure du flux)."""
    df = _m5(True)
    assert df["time"].iloc[-1].hour == 5

    outside = _engine(signal_session_start_hour=7, signal_session_end_hour=17).evaluate(
        "EURUSD", df, _Tick(), EUR
    )
    assert outside.side is None
    assert "outside_session" in outside.reason

    inside = _engine(signal_session_start_hour=0, signal_session_end_hour=6).evaluate(
        "EURUSD", df, _Tick(), EUR
    )
    assert inside.side is Side.BUY

    overnight = _engine(signal_session_start_hour=22, signal_session_end_hour=6).evaluate(
        "EURUSD", df, _Tick(), EUR
    )
    assert overnight.side is Side.BUY


def test_in_session_wraps_midnight_and_disables_on_full_day():
    assert in_session(10, 0, 24) is True
    assert in_session(None, 0, 24) is True
    assert in_session(7, 7, 17) is True
    assert in_session(17, 7, 17) is False  # borne de fin exclusive
    assert in_session(23, 22, 6) is True
    assert in_session(3, 22, 6) is True
    assert in_session(12, 22, 6) is False
    assert in_session(None, 7, 17) is False


def test_session_window_must_not_be_empty():
    with pytest.raises(ValueError):
        Settings(_env_file=None, signal_session_start_hour=8, signal_session_end_hour=8)
    # 0/24 reste la valeur « filtre desactive ».
    assert Settings(_env_file=None, signal_session_start_hour=0, signal_session_end_hour=24)
    assert Settings(_env_file=None, signal_session_start_hour=22, signal_session_end_hour=6)


def test_h1_trend_requires_enough_closed_bars():
    assert h1_trend_up(None) is None
    assert h1_trend_up(pd.DataFrame()) is None
    assert h1_trend_up(_h1(True).iloc[:20]) is None
    assert h1_trend_up(_h1(True)) is True
    assert h1_trend_up(_h1(False)) is False


def test_scanner_maps_regime_rejections_to_codes():
    assert classify_strategy_reason("rsi=57.0 spread=6pts mode=RULES adx_below_min 12.0<20.0") == "adx_below_min"
    assert classify_strategy_reason("rsi=57.0 RULES_BUY adx_unavailable") == "adx_below_min"
    assert classify_strategy_reason("rsi=57.0 RULES_BUY h1_trend_conflict") == "h1_trend_conflict"
    assert classify_strategy_reason("rsi=57.0 RULES_BUY h1_unavailable") == "h1_trend_conflict"
    assert classify_strategy_reason("rsi=57.0 RULES_BUY outside_session") == "outside_session"
    # Les motifs preexistants restent inchanges.
    assert classify_strategy_reason("rsi=57.0 RULES_BUY") == "no_direction"


def test_h1_rates_cache_reuses_last_sample_and_survives_failure():
    from src.main import BotOrchestrator

    calls: list[tuple[str, str]] = []

    class _Broker:
        def __init__(self, fail=False):
            self.fail = fail

        async def rates(self, symbol, timeframe=None, count=300):
            calls.append((symbol, timeframe))
            if self.fail:
                raise RuntimeError("feed down")
            return _h1(True).tail(count)

    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch._h1_cache = {}
    orch.broker = _Broker()

    first = asyncio.run(orch._h1_rates("EURUSD"))
    second = asyncio.run(orch._h1_rates("EURUSD"))

    assert first is second
    assert calls == [("EURUSD", "H1")]  # cache 5 min : un seul appel broker

    orch._h1_cache = {"EURUSD": (0.0, first)}
    orch.broker = _Broker(fail=True)
    stale = asyncio.run(orch._h1_rates("EURUSD"))
    assert stale is first  # echec transitoire : dernier echantillon conserve

    orch._h1_cache = {}
    assert asyncio.run(orch._h1_rates("EURUSD")) is None  # aucun echantillon -> fail-closed
