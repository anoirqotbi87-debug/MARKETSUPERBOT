"""Regression v1.5.7 : cooldown apres perte bloque indefiniment par un tick fige (marche ferme).

Incident live du 01/01/2027 : un SEUL SL bot (BTCUSDm, -2,39 USD) a 07:32:43 ; le cooldown
(15 min) a ete calcule avec l'heure d'un tick fige de Forex ferme (derniere cotation ~8h30
plus tot) -> 529 min restantes, re-armees a chaque rafraichissement (~402 lignes de log).
"""

import time

import numpy as np
import pandas as pd
import pytest

from src.core.config import Settings
from src.core.models import OrderResult, OrderStatus, SymbolSpec, Tick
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

BTC = SymbolSpec(
    symbol="BTCUSD",
    base_symbol="BTCUSD",
    digits=2,
    point=0.01,
    volume_min=0.01,
    volume_max=5,
    volume_step=0.01,
    trade_contract_size=1,
    stops_level=0,
    spread_points=300,
    trade_tick_value=1.0,
    trade_tick_size=0.01,
)

SPECS = {"EURUSD": EUR, "BTCUSD": BTC}


def _uptrend_df(rows: int = 200) -> pd.DataFrame:
    x = np.arange(rows)
    close = 1.0850 + x * 0.0003 + np.sin(x) * 0.001
    idx = pd.date_range("2026-01-01", periods=rows, freq="5min", tz="UTC")
    return pd.DataFrame({"time": idx, "open": close, "high": close + 0.001, "low": close - 0.001, "close": close, "tick_volume": 100})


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
    """Ticks parametrables par symbole : un symbole ouvert (crypto) et un symbole ferme (Forex)."""

    def __init__(self, df, tick_times):
        self.df = df
        self.tick_times = dict(tick_times)
        self.deals = []

    async def spec(self, symbol):
        return SPECS.get(symbol, EUR)

    async def tick(self, symbol):
        return Tick(symbol=symbol, bid=1.0850, ask=1.08505, time=int(self.tick_times[symbol]), point=0.00001)

    async def rates(self, symbol, count=300):
        return self.df

    async def history_deals(self, days=1):
        return list(self.deals)


def _make_orchestrator(execute_fn, broker):
    settings = Settings(
        _env_file=None,
        signal_engine_mode="RULES",
        signal_rsi_buy_max=100.0,
        signal_closed_bar_only=True,
        one_entry_per_symbol_per_bar=True,
        loss_cooldown_minutes=15,
        reconcile_block_minutes=15,
        magic_number=MAGIC,
    )
    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.state = _State()
    orch.bus = _Bus()
    orch.risk = RiskManager(settings, state_path=None)
    orch.broker = broker
    orch.strategy = StrategyEngine(settings, None, orch.risk)
    orch._rates_cache = {}
    orch._last_entry_bar = {}
    orch._entry_block_until = {}
    orch._cooldown_until = {}
    orch._cooldown_last_sync = 0.0
    orch.execute = execute_fn
    return orch


def _filled_execute(calls):
    async def fake_execute(req):
        calls.append(req)
        return OrderResult(ok=True, status=OrderStatus.FILLED, ticket=501, volume=0.01, filled_volume=0.01)

    return fake_execute


def _scenario():
    """Horloge locale ~= horloge serveur - 2h (serveur UTC+2) ; dernier tick Forex ~8h30 avant."""
    now = time.time()
    server_now = now + 7200.0
    stale_fx = server_now - 8.5 * 3600.0
    return now, server_now, stale_fx


@pytest.mark.asyncio
async def test_tick_fige_ne_gonfle_pas_le_cooldown_d_un_deal_recent():
    now, server_now, stale_fx = _scenario()
    calls = []
    broker = _Broker(_uptrend_df(200), {"EURUSD": stale_fx, "BTCUSD": server_now})
    broker.deals = [
        {"entry": 1, "magic": MAGIC, "profit": -2.39, "time": server_now - 30.0, "symbol": "BTCUSDm", "ticket": 901},
    ]
    orch = _make_orchestrator(_filled_execute(calls), broker)
    # Rafraichissement declenche par un symbole au marche ferme (tick fige) : avant correctif
    # le cooldown BTCUSD valait ~now + 529 min (31741 s).
    await orch.cycle_symbol("EURUSD")
    until = orch._cooldown_until.get("BTCUSD", 0.0)
    assert until > now
    assert until - time.time() <= 15 * 60 + 5  # borne a LOSS_COOLDOWN_MINUTES, jamais ~529 min


@pytest.mark.asyncio
async def test_tick_fige_ne_rearme_ni_ne_gonfle_un_cooldown_existant():
    now, server_now, stale_fx = _scenario()
    calls = []
    broker = _Broker(_uptrend_df(200), {"EURUSD": stale_fx, "BTCUSD": server_now})
    broker.deals = [
        {"entry": 1, "magic": MAGIC, "profit": -2.39, "time": server_now - 30.0, "symbol": "BTCUSDm", "ticket": 901},
    ]
    orch = _make_orchestrator(_filled_execute(calls), broker)
    await orch.cycle_symbol("BTCUSD")
    assert calls == []
    deadline = orch._cooldown_until["BTCUSD"]
    assert 0 < deadline - time.time() <= 15 * 60 + 5

    # Refresh suivant (61 s plus tard) declenche par le tick fige du Forex ferme : le meme deal
    # est deja consomme -> l'echeance ne bouge plus (pas de re-armement perpetuel).
    orch._cooldown_last_sync = now - 61.0
    await orch._refresh_loss_cooldowns(now + 61.0, stale_fx)
    assert orch._cooldown_until["BTCUSD"] == deadline

    # La fenetre ecoulee, le cooldown expire normalement meme avec la reference figee.
    orch._cooldown_last_sync = now - 61.0
    await orch._refresh_loss_cooldowns(now + 61.0 + 15 * 60 + 1, stale_fx)
    assert "BTCUSD" not in orch._cooldown_until


@pytest.mark.asyncio
async def test_deal_perdant_ancien_non_rebloque_par_un_tick_fige():
    now, server_now, stale_fx = _scenario()
    calls = []
    broker = _Broker(_uptrend_df(200), {"EURUSD": stale_fx, "BTCUSD": server_now})
    broker.deals = [
        {"entry": 1, "magic": MAGIC, "profit": -2.39, "time": server_now - 3600.0, "symbol": "BTCUSDm", "ticket": 902},
    ]
    orch = _make_orchestrator(_filled_execute(calls), broker)
    await orch.cycle_symbol("BTCUSD")
    assert len(calls) == 1  # deal vieux d'une heure : aucun cooldown, l'entree passe
    assert "BTCUSD" not in orch._cooldown_until
    # Un refresh ulterieur declenche par le tick fige du Forex ne cree pas de faux cooldown.
    orch._cooldown_last_sync = 0.0
    await orch._refresh_loss_cooldowns(now + 5.0, stale_fx)
    assert "BTCUSD" not in orch._cooldown_until


@pytest.mark.asyncio
async def test_ancre_horloge_serveur_conserve_le_tick_le_plus_recent():
    now, server_now, stale_fx = _scenario()
    broker = _Broker(_uptrend_df(200), {"EURUSD": stale_fx, "BTCUSD": server_now})
    orch = _make_orchestrator(_filled_execute([]), broker)
    await orch.cycle_symbol("BTCUSD")
    anchor = orch._server_clock_anchor
    assert anchor is not None
    assert anchor[0] == float(int(server_now))
    # Le tick fige du Forex (plus ancien) ne fait pas reculer l'ancre.
    await orch.cycle_symbol("EURUSD")
    assert orch._server_clock_anchor[0] == anchor[0]
