"""Non-regression pour la passe de revue du 2026-12-29 (coeur / execution).

Couverture :
1. ``RiskManager`` : une erreur d'ecriture transitoire (OSError) ne verrouille
   plus definitivement le moteur de risque (pas de ``risk_state_invalid``).
2. ``ExnessMT5Bridge.deals_count_since`` : les operations de balance ne sont
   plus comptees comme des entrees.
3. ``resolve_sl_tp_points`` : ``profile`` (SL_TP_PROFILE) est enfin applique ;
   ``AUTO`` conserve le calibrage par classe.
4. ``BotConfigPayload`` : timeframe hors bridge refuse, TP <= SL refuse.
5. ``RealTelemetryProvider.close_all_positions`` : seules les positions du bot
   (magic) sont cloturees.
"""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.api.routes import RealTelemetryProvider
from src.api.schemas import BotConfigPayload
from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
from src.core.config import Settings
from src.core.models import AccountState, OrderRequest, Side, SymbolSpec, TradeMode
from src.core.sl_tp import resolve_sl_tp_points
from src.risk.manager import RiskManager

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


def _account() -> AccountState:
    return AccountState(
        login=123,
        server="test-server",
        currency="USD",
        trade_mode=TradeMode.DEMO,
        balance=10000.0,
        equity=10000.0,
        margin=0.0,
        margin_free=10000.0,
        connected=True,
    )


def _request() -> OrderRequest:
    return OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.01,
        stop_loss_points=150,
        take_profit_points=300,
        entry_price=1.085,
    )


@pytest.mark.asyncio
async def test_transient_state_write_error_does_not_latch_state_error(tmp_path):
    """Un echec d'ecriture transitoire ne doit pas bloquer toutes les entrees."""
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    state_path = blocker / "risk.json"  # parent non repertoire -> OSError a l'ecriture
    manager = RiskManager(Settings(_env_file=None), state_path=str(state_path))

    manager.update_day(_account())

    assert manager._state_error is False
    decision = await manager.evaluate_order(
        _request(), EUR, _account(), [], margin_estimate=100.0, trades_today=0
    )
    assert "risk_state_invalid" not in decision.reasons


@pytest.mark.asyncio
async def test_deals_count_since_ignores_balance_operations():
    """Les deals de balance (depot/credit) ne doivent pas compter comme entrees."""
    settings = Settings(_env_file=None, dry_run=False, real_cent_max_trades=400)
    bridge = ExnessMT5Bridge(settings, dry_run=False)
    now = 1_700_000_000
    deals = [
        SimpleNamespace(type=0, entry=0, time=now + 10, magic=settings.magic_number),
        SimpleNamespace(type=1, entry=0, time=now + 11, magic=0),
        SimpleNamespace(type=2, entry=0, time=now + 12, magic=0),  # balance
        SimpleNamespace(type=3, entry=0, time=now + 13, magic=0),  # credit
    ]

    class StubMT5:
        @staticmethod
        def history_deals_get(_date_from, _date_to):
            return deals

    bridge.mt5 = StubMT5
    counts = await bridge.deals_count_since(now)

    assert counts == {"total_entry": 2, "bot_entry": 1}


def test_sl_tp_profile_forces_class_defaults_but_auto_keeps_symbol_class():
    settings = Settings(_env_file=None, stop_loss_points=150, take_profit_points=300)

    assert resolve_sl_tp_points("EURUSD", None, None, "AUTO", settings=settings) == (150.0, 300.0)
    assert resolve_sl_tp_points("BTCUSD", None, None, "AUTO", settings=settings) == (15000.0, 30000.0)
    assert resolve_sl_tp_points("EURUSD", None, None, "METALS", settings=settings) == (500.0, 1000.0)
    assert resolve_sl_tp_points("BTCUSD", None, None, "FOREX", settings=settings) == (150.0, 300.0)
    # Explicit points always win over the profile.
    assert resolve_sl_tp_points("EURUSD", 220, 440, "METALS", settings=settings) == (220.0, 440.0)


def test_payload_rejects_unknown_timeframe():
    assert BotConfigPayload(timeframe=" m15 ").timeframe == "M15"
    with pytest.raises(ValidationError):
        BotConfigPayload(timeframe="M7")


def test_payload_rejects_take_profit_not_above_stop_loss():
    with pytest.raises(ValidationError):
        BotConfigPayload(stop_loss_points=300, take_profit_points=300)
    with pytest.raises(ValidationError):
        BotConfigPayload(
            metals_stop_loss_points=500,
            metals_take_profit_points=400,
        )


@pytest.mark.asyncio
async def test_close_all_positions_only_touches_bot_magic():
    """« Tout cloturer » ne doit jamais fermer une position manuelle (magic 0)."""
    settings = Settings(_env_file=None, magic_number=20261211)
    positions = [
        SimpleNamespace(ticket=1, magic=20261211),
        SimpleNamespace(ticket=2, magic=0),
        SimpleNamespace(ticket=3, magic=20261211),
    ]

    class StubBroker:
        async def positions(self):
            return positions

    provider = RealTelemetryProvider.__new__(RealTelemetryProvider)
    provider._settings = settings
    provider._orchestrator = SimpleNamespace(broker=StubBroker())
    provider._add_log = lambda *args, **kwargs: None
    closed: list[int] = []

    async def _close(ticket: int) -> bool:
        closed.append(ticket)
        return True

    provider.close_position = _close  # type: ignore[method-assign]

    assert await provider.close_all_positions() is True
    assert closed == [1, 3]
