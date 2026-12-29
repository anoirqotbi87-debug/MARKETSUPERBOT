"""Garde-fou a deux niveaux (2026-12-29) : bot scope magic_number + compte catastrophique.

Couvre :
- valeurs par defaut (flag desactive = comportement historique inchange) et validation croisee ;
- P&L du jour du bot : closing deals du magic uniquement (profit+commission+swap), hors manuel,
  hors deals d'ouverture et hors veille ; + flottant des positions du bot seulement ;
- seuils bot : perte journaliere, drawdown depuis le pic intraday, SL consecutifs ;
- rearmement automatique au rollover UTC pour les raisons bot ;
- garde-fou compte (marge < seuil, baisse equity >= seuil) : permanent, jamais auto-rearme ;
- evaluate_order bloque avec les codes bot_* et les seuils historiques sont ignores quand le flag est actif ;
- persistance version 1 + cle additive bot_peak_pnl (roundtrip, validation, compatibilite) ;
- orchestrateur : refresh_state alimente les metriques bot et tolere un broker sans historique ;
- provider : snapshot compte et config exposent les nouveaux champs ;
- classifier scanner : nouveaux codes de raison.
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.agents.agents import RiskGuardAgent
from src.api.routes import RealTelemetryProvider
from src.api.schemas import BotConfigPayload
from src.core.config import Settings
from src.core.models import AccountState, OrderRequest, Side, SymbolSpec, TradeMode
from src.core.scanner import classify_risk_reason
from src.core.state import AppState
from src.main import BotOrchestrator
from src.risk.manager import RiskManager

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


def _account(equity: float = 1000.0, margin: float = 0.0, margin_free: float | None = None) -> AccountState:
    return AccountState(
        login=123,
        server="test-server",
        currency="USD",
        trade_mode=TradeMode.DEMO,
        balance=equity,
        equity=equity,
        margin=margin,
        margin_free=equity - margin if margin_free is None else margin_free,
        connected=True,
    )


def _guard_settings(**kwargs) -> Settings:
    base = dict(
        _env_file=None,
        risk_bot_guard_enabled=True,
        risk_bot_max_daily_loss_pct=10.0,
        risk_bot_max_drawdown_pct=20.0,
        risk_bot_max_consecutive_losses=4,
        account_kill_margin_level_pct=200.0,
        account_kill_equity_drop_pct=50.0,
    )
    base.update(kwargs)
    return Settings(**base)


class _Bus:
    def __init__(self):
        self.events = []

    async def publish(self, topic, payload):
        self.events.append((topic, payload))


class _SnapState:
    def __init__(self, data=None):
        self.data = data or {}

    def snapshot(self):
        return dict(self.data)

    def update(self, **kwargs):
        self.data.update(kwargs)


def _deal(magic, entry, profit, *, commission=0.0, swap=0.0, when=None):
    return SimpleNamespace(
        magic=magic,
        entry=entry,
        profit=profit,
        commission=commission,
        swap=swap,
        time=when if when is not None else datetime.now(timezone.utc).timestamp(),
    )


class _DealBroker:
    def __init__(self, account: AccountState, positions=None, deals=None):
        self._account = account
        self._positions = positions or []
        self._deals = deals or []
        self.history_calls = 0

    async def account(self):
        return self._account

    async def positions(self):
        return self._positions

    async def history_deals(self, days=1):
        self.history_calls += 1
        return list(self._deals)


def _orchestrator(settings, risk, broker):
    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.risk = risk
    orch.broker = broker
    orch.state = AppState(connected=True)
    orch.bus = _Bus()
    orch._bot_pnl_cache = None
    return orch


# --- Configuration -----------------------------------------------------------


def test_guard_settings_default_off_and_coherence():
    defaults = Settings(_env_file=None)
    assert defaults.risk_bot_guard_enabled is False
    assert defaults.risk_bot_max_daily_loss_pct == 10.0
    assert defaults.risk_bot_max_drawdown_pct == 20.0
    assert defaults.risk_bot_max_consecutive_losses == 4
    assert defaults.account_kill_margin_level_pct == 0.0
    assert defaults.account_kill_equity_drop_pct == 0.0

    # Flag desactive : l'incoherence bot n'est pas bloquante (comportement historique).
    Settings(_env_file=None, risk_bot_guard_enabled=False, risk_bot_max_daily_loss_pct=30.0, risk_bot_max_drawdown_pct=20.0)
    with pytest.raises(ValidationError):
        _guard_settings(risk_bot_max_daily_loss_pct=25.0, risk_bot_max_drawdown_pct=20.0)
    with pytest.raises(ValidationError):
        _guard_settings(risk_bot_max_daily_loss_pct=20.0, risk_bot_max_drawdown_pct=20.0)


def test_bot_config_payload_guard_fields_and_coherence():
    ok = BotConfigPayload(
        risk_bot_guard_enabled=True,
        risk_bot_max_daily_loss_pct=10.0,
        risk_bot_max_drawdown_pct=20.0,
        risk_bot_max_consecutive_losses=4,
        account_kill_margin_level_pct=200.0,
        account_kill_equity_drop_pct=50.0,
    )
    assert ok.risk_bot_guard_enabled is True and ok.account_kill_margin_level_pct == 200.0
    with pytest.raises(ValidationError):
        BotConfigPayload(risk_bot_guard_enabled=True, risk_bot_max_daily_loss_pct=25.0, risk_bot_max_drawdown_pct=20.0)
    # Flag desactive : pas de contrainte croisee bot.
    off = BotConfigPayload(risk_bot_guard_enabled=False, risk_bot_max_daily_loss_pct=25.0, risk_bot_max_drawdown_pct=20.0)
    assert off.risk_bot_guard_enabled is False


# --- Comportement historique preserve ---------------------------------------


def test_default_off_preserves_legacy_total_equity_guard():
    settings = Settings(_env_file=None, risk_state_path=None)
    risk = RiskManager(settings, state_path=None)
    account = _account(1000.0)
    risk.update_day(account)
    # Metriques bot catastrophiques mais flag desactive : ignorees par RiskGuard.
    risk.update_bot_day(-500.0, consecutive_losses=10)
    agent = RiskGuardAgent(risk, _SnapState(), _Bus(), interval=0.01)
    snap = {"account": {"equity": 970.0, "margin": 0.0}}
    triggered = agent.evaluate_guard(snap)
    assert triggered is not None
    assert triggered[0] == "max_daily_loss"
    assert triggered[1] == pytest.approx(3.0)

    # Une perte totale de 1% ne declenche rien meme si le bot est en perte enorme.
    risk.update_bot_day(-500.0, consecutive_losses=10)
    calm = agent.evaluate_guard({"account": {"equity": 990.0, "margin": 0.0}})
    assert calm is None


# --- P&L du jour du bot ------------------------------------------------------


def test_bot_realized_filters_magic_entry_type_and_day():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    now = datetime.now(timezone.utc)
    epoch = datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp()
    yesterday = epoch - 3600
    deals = [
        # Manuel (magic 0) : ignore.
        _deal(0, "OUT", -500.0, when=epoch + 10),
        # Ouverture bot (entry IN) : ignoree.
        _deal(MAGIC, "IN", 999.0, when=epoch + 20),
        # Autre EA : ignore.
        _deal(999, "OUT", -400.0, when=epoch + 30),
        # Veille : ignoree.
        _deal(MAGIC, "OUT", -300.0, when=yesterday),
        # Closing deals bot du jour : -30 - 2 - 1 = -33 ; puis +12.
        _deal(MAGIC, "OUT", -30.0, commission=-2.0, swap=-1.0, when=epoch + 100),
        _deal(MAGIC, 1, 10.0, commission=2.0, when=epoch + 200),
    ]
    orch = _orchestrator(settings, risk, _DealBroker(_account(), deals=deals))
    realized, consecutive = orch._bot_realized_since(deals, epoch, MAGIC)
    assert realized == pytest.approx(-21.0)
    # Dernier trade gagnant : aucune serie de pertes en cours.
    assert consecutive == 0


def test_bot_consecutive_losses_counts_trailing_streak():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    now = datetime.now(timezone.utc)
    epoch = datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp()
    deals = [
        _deal(MAGIC, "OUT", -10.0, when=epoch + 10),
        _deal(MAGIC, "OUT", 25.0, when=epoch + 20),
        _deal(MAGIC, "OUT", -12.0, when=epoch + 30),
        _deal(MAGIC, "OUT", -8.0, when=epoch + 40),
        # Manuel posterieur ignore : ne casse pas la serie du bot.
        _deal(0, "OUT", 500.0, when=epoch + 50),
    ]
    orch = _orchestrator(settings, risk, _DealBroker(_account(), deals=deals))
    realized, consecutive = orch._bot_realized_since(deals, epoch, MAGIC)
    assert realized == pytest.approx(-5.0)
    assert consecutive == 2


@pytest.mark.asyncio
async def test_refresh_state_bot_guard_ignores_manual_positions_and_losses():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    now = datetime.now(timezone.utc)
    epoch = datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp()
    account = _account(1000.0, margin=100.0)
    bot_pos = SimpleNamespace(ticket=1, symbol="BTCUSDc", side="BUY", volume=0.5, price_open=1.0, sl=0.0, tp=0.0, profit=-20.0, magic=MAGIC, time=0)
    manual_pos = SimpleNamespace(ticket=2, symbol="XAUUSDc", side="SELL", volume=0.5, price_open=1.0, sl=0.0, tp=0.0, profit=-5000.0, magic=0, time=0)
    deals = [
        _deal(0, "OUT", -5000.0, when=epoch + 5),  # manuel : ignore
        _deal(MAGIC, "OUT", -30.0, commission=-1.0, when=epoch + 10),
    ]
    broker = _DealBroker(account, positions=[bot_pos, manual_pos], deals=deals)
    orch = _orchestrator(settings, risk, broker)

    await orch.refresh_state()

    assert risk.bot_pnl_today == pytest.approx(-51.0)  # -31 realise bot + -20 flottant bot uniquement
    assert risk.bot_consecutive_losses == 1
    assert risk.bot_daily_loss_pct() == pytest.approx(5.1)
    # Le flottant manuel (-5000) n'entre pas dans la perte bot.
    assert risk.bot_guard_verdict() is None
    assert orch.state.snapshot().get("account", {}).get("equity") == pytest.approx(1000.0)


@pytest.mark.asyncio
async def test_refresh_state_tolerates_broker_without_history():
    class _NoHistoryBroker:
        async def account(self):
            return _account(1000.0)

        async def positions(self):
            return []

    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    orch = _orchestrator(settings, risk, _NoHistoryBroker())
    await orch.refresh_state()
    assert risk.bot_pnl_today is None
    assert risk.bot_guard_verdict() is None


# --- Seuils bot ---------------------------------------------------------------


def test_bot_guard_daily_loss_threshold_and_verdict():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_bot_day(-99.0)
    assert risk.bot_guard_verdict() is None
    risk.update_bot_day(-100.0)
    verdict = risk.bot_guard_verdict()
    assert verdict is not None and verdict[0] == "bot_daily_loss"
    assert verdict[1] == pytest.approx(10.0)


def test_bot_guard_drawdown_from_intraday_peak():
    settings = _guard_settings(risk_bot_max_daily_loss_pct=25.0, risk_bot_max_drawdown_pct=28.0)
    risk = RiskManager(settings, state_path=None)
    risk.update_day(_account(1000.0))
    risk.update_bot_day(100.0)  # pic intraday a +100
    risk.update_bot_day(-220.0)  # perte jour 22% (<25%), dd = 320/1100 = 29.09% (>=28%)
    verdict = risk.bot_guard_verdict()
    assert verdict is not None and verdict[0] == "bot_drawdown"
    assert verdict[1] == pytest.approx(320.0 / 1100.0 * 100.0)
    assert risk.bot_daily_loss_pct() == pytest.approx(22.0)


def test_bot_guard_consecutive_losses_breaker():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    risk.update_day(_account(1000.0))
    risk.update_bot_day(-1.0, consecutive_losses=3)
    assert risk.bot_guard_verdict() is None
    risk.update_bot_day(-1.0, consecutive_losses=4)
    verdict = risk.bot_guard_verdict()
    assert verdict == ("bot_consecutive_losses", 4.0)
    # Coupe-circuit desactivable avec 0.
    risk.s = _guard_settings(risk_bot_max_consecutive_losses=0)
    assert risk.bot_guard_verdict() is None


@pytest.mark.asyncio
async def test_risk_guard_triggers_bot_verdict_and_auto_clears_at_rollover(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings(risk_state_path=str(path))
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_bot_day(-150.0)
    state = _SnapState({"running": True, "paused": False, "kill_switch": False, "account": {"equity": 1000.0, "margin": 0.0}})
    bus = _Bus()
    agent = RiskGuardAgent(risk, state, bus, interval=0.01)
    task = asyncio.create_task(agent.run())
    try:
        for _ in range(50):
            if risk.kill_switch:
                break
            await asyncio.sleep(0.01)
    finally:
        agent.stop()
        await task
    assert risk.kill_switch is True and risk.kill_reason == "bot_daily_loss"
    assert any(topic == "risk.kill" and payload["reason"] == "bot_daily_loss" for topic, payload in bus.events)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_switch"] is True and payload["kill_reason"] == "bot_daily_loss"

    # Rollover UTC le lendemain : les raisons bot s'auto-rearment, les metriques bot repartent de zero.
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    payload["date"] = yesterday
    path.write_text(json.dumps(payload), encoding="utf-8")
    rolled_manager = RiskManager(settings, state_path=str(path))
    assert rolled_manager.kill_switch is True
    assert rolled_manager.update_day(account) is True
    assert rolled_manager.kill_switch is False and rolled_manager.kill_reason is None
    assert rolled_manager.kill_auto_cleared is True and rolled_manager.kill_auto_cleared_reason == "bot_daily_loss"
    assert rolled_manager.bot_pnl_today is None
    assert rolled_manager.bot_peak_pnl == 0.0 and rolled_manager.bot_consecutive_losses == 0


# --- Garde-fou catastrophique compte -----------------------------------------


def test_account_guard_margin_level_threshold():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    risk.update_day(_account(1000.0))
    # equity 700 / marge 400 = 175% < 200% -> declenche.
    low = _account(700.0, margin=400.0)
    verdict = risk.account_guard_verdict(low)
    assert verdict is not None and verdict[0] == "account_margin_level"
    assert verdict[1] == pytest.approx(175.0)
    # equity 900 / marge 400 = 225% >= 200% -> ok.
    assert risk.account_guard_verdict(_account(900.0, margin=400.0)) is None
    # Sans marge engagee : pas de niveau de marge calculable, pas de declenchement.
    assert risk.account_guard_verdict(_account(900.0, margin=0.0)) is None
    assert risk.account_margin_level_pct(_account(900.0, margin=0.0)) is None


def test_account_guard_equity_drop_threshold():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    risk.update_day(_account(1000.0))
    assert risk.account_guard_verdict(_account(520.0)) is None  # -48% < 50%
    verdict = risk.account_guard_verdict(_account(500.0))  # -50% >= 50%
    assert verdict is not None and verdict[0] == "account_equity_low"
    assert verdict[1] == pytest.approx(50.0)


def test_account_guard_catastrophic_kill_is_permanent_across_rollover(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings(risk_state_path=str(path))
    account = _account(1000.0, margin=100.0)
    risk = RiskManager(settings, state_path=str(path))
    risk.update_day(account)
    # Le compte plonge : marge 600, equity 700 -> 116.7% < 200%.
    risk.update_day(_account(700.0, margin=600.0))
    risk.update_bot_day(0.0)
    agent = RiskGuardAgent(risk, _SnapState(), _Bus(), interval=0.01)
    triggered = agent.evaluate_guard({"account": {"equity": 700.0, "margin": 600.0}})
    assert triggered is not None and triggered[0] == "account_margin_level"
    risk.activate_kill(triggered[0])
    assert risk.kill_reason == "account_margin_level"

    # Le lendemain UTC : PAS de rearmement automatique.
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["date"] = yesterday
    path.write_text(json.dumps(payload), encoding="utf-8")
    rolled = RiskManager(settings, state_path=str(path))
    assert rolled.kill_switch is True and rolled.kill_reason == "account_margin_level"
    assert rolled.update_day(_account(1000.0)) is True
    assert rolled.kill_switch is True
    assert rolled.kill_reason == "account_margin_level"
    assert rolled.kill_auto_cleared is False

    # Seule une reinitialisation explicite libere le kill-switch.
    rolled.reset_anchors(_account(1000.0), clear_kill=True)
    assert rolled.kill_switch is False and rolled.kill_reason is None


def test_account_guard_inactive_when_thresholds_zero():
    settings = _guard_settings(account_kill_margin_level_pct=0.0, account_kill_equity_drop_pct=0.0)
    risk = RiskManager(settings, state_path=None)
    risk.update_day(_account(1000.0))
    assert risk.account_guard_verdict(_account(100.0, margin=500.0)) is None


@pytest.mark.asyncio
async def test_risk_guard_escalates_existing_auto_kill_to_permanent_account_kill(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings(risk_state_path=str(path))
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    # Kill auto deja actif (ex. max_drawdown historique) : le compte chute ensuite de 60%.
    risk.activate_kill("max_drawdown")
    state = _SnapState(
        {
            "running": False,
            "paused": True,
            "kill_switch": True,
            "account": {"equity": 400.0, "margin": 0.0},
        }
    )
    bus = _Bus()
    agent = RiskGuardAgent(risk, state, bus, interval=0.01)
    task = asyncio.create_task(agent.run())
    try:
        for _ in range(50):
            if risk.kill_reason == "account_equity_low":
                break
            await asyncio.sleep(0.01)
    finally:
        agent.stop()
        await task
    assert risk.kill_switch is True and risk.kill_reason == "account_equity_low"
    assert any(topic == "risk.kill" and payload["reason"] == "account_equity_low" and payload.get("escalated") for topic, payload in bus.events)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_reason"] == "account_equity_low"
    # Ce motif catastrophique survit au rollover UTC.
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    payload["date"] = yesterday
    path.write_text(json.dumps(payload), encoding="utf-8")
    rolled = RiskManager(settings, state_path=str(path))
    assert rolled.update_day(_account(400.0)) is True
    assert rolled.kill_switch is True and rolled.kill_reason == "account_equity_low"
    assert rolled.kill_auto_cleared is False


# --- evaluate_order : blocage effectif ---------------------------------------


@pytest.mark.asyncio
async def test_evaluate_order_blocks_with_bot_daily_loss_and_ignores_legacy_thresholds():
    # Seuils historiques tres serrs (1% / 2%) mais flag actif : seuls les seuils bot comptent.
    settings = _guard_settings(max_daily_loss_pct=1.0, max_drawdown_pct=2.0)
    risk = RiskManager(settings, state_path=None)
    account = _account(1000.0)
    risk.update_day(account)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    # Perte totale 3% (au-dessus du legacy 1%) mais bot plat : autorise par le garde-fou bot.
    flat = _account(970.0)
    risk.update_day(flat)
    risk.update_bot_day(0.0)
    risk._last_account = flat
    # Le legacy serait bloque ; ici la seule verification est le verdict (pas de sizing complet).
    assert risk.bot_guard_verdict() is None
    # Perte bot de 12% : blocage avec le code bot_max_daily_loss.
    risk.update_bot_day(-120.0)
    dec = await risk.evaluate_order(req, EUR, flat, [], margin_estimate=100.0)
    assert dec.allowed is False
    assert dec.reasons and dec.reasons[0].startswith("bot_max_daily_loss")
    assert classify_risk_reason(dec.reasons[0]) == "max_daily_loss"


@pytest.mark.asyncio
async def test_evaluate_order_blocks_with_bot_consecutive_losses():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_bot_day(-1.0, consecutive_losses=4)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    dec = await risk.evaluate_order(req, EUR, account, [], margin_estimate=100.0)
    assert dec.allowed is False
    assert dec.reasons and dec.reasons[0].startswith("bot_max_consecutive_losses")
    assert classify_risk_reason(dec.reasons[0]) == "bot_max_consecutive_losses"


@pytest.mark.asyncio
async def test_evaluate_order_account_guard_blocks_even_when_bot_flat():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    account = _account(1000.0, margin=100.0)
    risk.update_day(account)
    risk.update_bot_day(0.0)
    squeezed = _account(700.0, margin=500.0)  # niveau de marge 140% < 200%
    risk.update_day(squeezed)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)
    dec = await risk.evaluate_order(req, EUR, squeezed, [], margin_estimate=10.0)
    assert dec.allowed is False
    assert dec.reasons and dec.reasons[0].startswith("account_margin_level")
    assert classify_risk_reason(dec.reasons[0]) == "account_margin_level"


# --- Persistance version 1 + bot_peak_pnl ------------------------------------


def test_risk_state_v1_without_bot_peak_loads_and_roundtrips(tmp_path):
    path = tmp_path / "risk.json"
    account = _account(1000.0)
    today = datetime.now(timezone.utc).date().isoformat()
    legacy = {
        "version": 1,
        "account": RiskManager._account_key(account),
        "date": today,
        "day_start_equity": 1000.0,
        "peak_equity": 1000.0,
        "kill_switch": False,
    }
    path.write_text(json.dumps(legacy), encoding="utf-8")
    settings = _guard_settings(risk_state_path=str(path))
    manager = RiskManager(settings, state_path=str(path))
    manager.update_day(account)
    assert manager._state_error is False
    assert manager.bot_peak_pnl == 0.0
    assert manager.day_start_equity == 1000.0

    manager.update_bot_day(55.0)
    manager.update_bot_day(30.0)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert payload["bot_peak_pnl"] == pytest.approx(55.0)

    restarted = RiskManager(settings, state_path=str(path))
    restarted.update_day(account)
    assert restarted._state_error is False
    assert restarted.bot_peak_pnl == pytest.approx(55.0)
    restarted.update_bot_day(30.0)
    assert restarted.bot_peak_pnl == pytest.approx(55.0)


@pytest.mark.parametrize("bad_value", ["abc", True, None])
def test_risk_state_invalid_bot_peak_fails_closed(tmp_path, bad_value):
    path = tmp_path / "risk.json"
    account = _account(1000.0)
    today = datetime.now(timezone.utc).date().isoformat()
    payload = {
        "version": 1,
        "account": RiskManager._account_key(account),
        "date": today,
        "day_start_equity": 1000.0,
        "peak_equity": 1000.0,
        "kill_switch": False,
        "bot_peak_pnl": bad_value,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    manager = RiskManager(_guard_settings(risk_state_path=str(path)), state_path=str(path))
    # Tout ce qui n'est pas convertible en float fini (texte, booleen, None) est rejete fail-closed.
    assert manager._state_error is True


# --- Provider : exposition snapshot + config ---------------------------------


def _provider(settings, risk, account_dict):
    provider = object.__new__(RealTelemetryProvider)
    provider._settings = settings
    provider._suffix = "c"
    provider._logs = []
    provider._notify = lambda *args, **kwargs: None
    state = SimpleNamespace(snapshot=lambda: {"account": account_dict, "running": False, "paused": True, "kill_switch": False})
    provider._orchestrator = SimpleNamespace(state=state, risk=risk, broker=SimpleNamespace(last_ping_ms=5), agents=[])
    return provider


def test_provider_exposes_bot_guard_snapshot_and_config():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    account = _account(1000.0, margin=500.0)
    risk.update_day(account)
    risk.update_bot_day(-125.0, consecutive_losses=2)
    account_dict = account.to_dict()
    account_dict["dual"] = {"profit": {"standard": 0.0}}
    provider = _provider(settings, risk, account_dict)

    snap = provider.get_account_snapshot()
    assert snap.bot_guard_enabled is True
    assert snap.bot_pnl_today_raw == pytest.approx(-125.0)
    assert snap.bot_daily_loss_pct == pytest.approx(12.5)
    assert snap.bot_drawdown_pct == pytest.approx(12.5)
    assert snap.bot_consecutive_losses == 2
    assert snap.account_margin_level_pct == pytest.approx(200.0)
    assert snap.day_start_equity_raw == pytest.approx(1000.0)

    cfg = provider.get_config()
    assert cfg.risk_bot_guard_enabled is True
    assert cfg.risk_bot_max_daily_loss_pct == 10.0
    assert cfg.risk_bot_max_drawdown_pct == 20.0
    assert cfg.risk_bot_max_consecutive_losses == 4
    assert cfg.account_kill_margin_level_pct == 200.0
    assert cfg.account_kill_equity_drop_pct == 50.0


# --- Scanner : nouveaux codes de raison --------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("bot_max_daily_loss 12.50% >= 10.0%", "max_daily_loss"),
        ("bot_max_drawdown 21.00% >= 20.0%", "max_drawdown"),
        ("bot_max_consecutive_losses 4 >= 4", "bot_max_consecutive_losses"),
        ("account_margin_level 150% < 200.0%", "account_margin_level"),
        ("account_equity_low 55.00% >= 50.0%", "account_equity_low"),
    ],
)
def test_classify_risk_reason_dual_guard_codes(message, expected):
    assert classify_risk_reason(message) == expected
