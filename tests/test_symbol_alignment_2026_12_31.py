import asyncio
from types import SimpleNamespace

import pandas as pd
import pytest

from src.api.routes import RealTelemetryProvider, _enabled_symbols
from src.core.config import Settings


def make_settings(symbols="EURUSD,GBPUSD"):
    return Settings(
        _env_file=None,
        symbols=symbols,
        exness_symbol_suffix="c",
        timeframe="M5",
    )


def make_rates_df():
    return pd.DataFrame(
        [
            {"time": 1767225600, "open": 1.1000, "high": 1.1010, "low": 1.0990, "close": 1.1005, "tick_volume": 10},
            {"time": 1767225900, "open": 1.1005, "high": 1.1020, "low": 1.1000, "close": 1.1015, "tick_volume": 12},
        ]
    )


class CentBroker:
    """Simule un compte Exness Cent : EURUSD -> EURUSDMc, GBPUSD -> GBPUSDc."""

    def __init__(self):
        self.rates_calls = []

    async def resolve_symbol(self, symbol):
        mapping = {"EURUSD": "EURUSDMc", "GBPUSD": "GBPUSDc"}
        return mapping.get(str(symbol).upper(), symbol)

    async def rates(self, symbol, timeframe=None, count=200):
        self.rates_calls.append(symbol)
        return make_rates_df()


def make_orchestrator(broker, state):
    return SimpleNamespace(
        broker=broker,
        state=SimpleNamespace(snapshot=lambda: dict(state)),
        risk=SimpleNamespace(kill_switch=False),
    )


@pytest.mark.asyncio
async def test_cockpit_symbols_follow_real_broker_symbols():
    broker = CentBroker()
    state = {
        "connected": True,
        "account": {},
        "positions": [
            {
                "ticket": 2536351820,
                "symbol": "EURUSDMc",
                "side": "BUY",
                "volume": 0.01,
                "price_open": 1.1,
                "sl": 0.0,
                "tp": 0.0,
                "profit": 0.0,
                "time": 0,
                "magic": 20261211,
            }
        ],
        "ticks": {"EURUSD": {"symbol": "EURUSDMc", "bid": 1.1000, "ask": 1.1002, "time": 0, "point": 0.00001}},
        "last_signal": {"symbol": "EURUSD", "side": "BUY", "proba": 0.82, "confidence": 0.82},
    }
    provider = RealTelemetryProvider(make_orchestrator(broker, state), make_settings())
    events = []
    provider.subscribe(events.append)

    provider._running = True
    candle_task = asyncio.create_task(provider._candle_loop())
    tick_task = asyncio.create_task(provider._tick_loop())
    try:
        deadline = asyncio.get_event_loop().time() + 4.0
        while asyncio.get_event_loop().time() < deadline:
            has_candles = "EURUSDMc" in provider._candles and "GBPUSDc" in provider._candles
            has_tick = any(e.get("topic") == "tick" and e["payload"]["symbol"] == "EURUSDMc" for e in events)
            if has_candles and has_tick:
                break
            await asyncio.sleep(0.05)
    finally:
        candle_task.cancel()
        tick_task.cancel()
        await asyncio.gather(candle_task, tick_task, return_exceptions=True)

    # Les bougies sont indexees sous le symbole reel du broker (et non EURUSDc).
    assert "EURUSDMc" in provider._candles
    assert "EURUSDc" not in provider._candles
    assert "GBPUSDc" in provider._candles
    assert len(provider.get_candles("EURUSDMc", "M5", 200)) == 2

    # Config, symboles actifs et positions partagent la meme cle canonique.
    assert provider.get_symbols() == ["EURUSDMc", "GBPUSDc"]
    assert _enabled_symbols(provider) == ["EURUSDMc", "GBPUSDc"]
    assert provider.get_config().symbols == ["EURUSDMc", "GBPUSDc"]
    positions = provider.get_positions()
    assert [p.symbol for p in positions] == ["EURUSDMc"]

    # Ticks et signaux diffuses sous le meme symbole que les positions.
    tick_events = [e for e in events if e.get("topic") == "tick"]
    assert tick_events and all(e["payload"]["symbol"] == "EURUSDMc" for e in tick_events)
    signal_events = [e for e in events if e.get("topic") == "signal"]
    assert signal_events and signal_events[0]["payload"]["symbol"] == "EURUSDMc"
    candle_events = [e for e in events if e.get("topic") == "candles"]
    assert sorted(e["payload"]["symbol"] for e in candle_events) == ["EURUSDMc", "GBPUSDc"]


@pytest.mark.asyncio
async def test_canonical_symbol_maps_raw_and_base_after_resolution():
    broker = CentBroker()
    provider = RealTelemetryProvider(make_orchestrator(broker, {"connected": True}), make_settings())

    assert await provider._resolve_display_symbol("EURUSD") == "EURUSDMc"
    assert provider._canonical_symbol("EURUSDMc") == "EURUSDMc"
    assert provider._canonical_symbol("EURUSDmc") == "EURUSDMc"
    assert provider._canonical_symbol("EURUSD") == "EURUSDMc"
    # Un symbole deja suffixe (ancien format) est realigne sur le symbole broker.
    assert provider._canonical_symbol("EURUSDc") == "EURUSDMc"
    # Symbole inconnu de la config : suffixe historique conserve.
    assert provider._canonical_symbol("XAUUSD") == "XAUUSDc"


@pytest.mark.asyncio
async def test_symbols_fallback_when_broker_has_no_resolver_or_returns_base():
    class NoResolverBroker:
        pass

    class PaperLikeBroker:
        async def resolve_symbol(self, symbol):
            return str(symbol).upper()

    class FailingBroker:
        async def resolve_symbol(self, symbol):
            raise RuntimeError("broker offline")

    for broker in (NoResolverBroker(), PaperLikeBroker(), FailingBroker()):
        provider = RealTelemetryProvider(make_orchestrator(broker, {"connected": True}), make_settings("EURUSD"))
        assert await provider._resolve_display_symbol("EURUSD") == "EURUSDc"
        assert provider.get_symbols() == ["EURUSDc"]
        assert provider.get_config().symbols == ["EURUSDc"]
        assert provider._canonical_symbol("EURUSD") == "EURUSDc"
        assert provider._canonical_symbol("EURUSDc") == "EURUSDc"


@pytest.mark.asyncio
async def test_canonical_symbol_before_resolution_keeps_concrete_broker_symbol():
    provider = RealTelemetryProvider(make_orchestrator(CentBroker(), {"connected": True}), make_settings())
    # Avant toute resolution : un symbole broker plus long que la base reste intact,
    # tandis qu'une base seule retombe sur le suffixe configure.
    assert provider._canonical_symbol("EURUSDMc") == "EURUSDMc"
    assert provider._canonical_symbol("EURUSD") == "EURUSDc"
