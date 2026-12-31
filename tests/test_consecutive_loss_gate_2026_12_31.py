"""Garde-fou SL consecutifs deductible (2026-12-31, v1.5.2).

Couvre :
- compteur : chaque cloture perdante du bot +1, chaque cloture gagnante -1 (plancher 0),
  cloture nulle neutre ; deals manuels / autres EA / ouverture ignores ;
- tant que compteur < seuil (defaut 4) : trading permis (verdict None, evaluate_order OK) ;
- au seuil : gel des nouvelles entrees via RiskGuardAgent (paused=True, SANS kill-switch) et
  evaluate_order bloque avec bot_max_consecutive_losses ;
- un trade gagnant qui ramene le compteur sous le seuil leve le gel automatiquement ;
- rollover UTC : compteur remis a 0 -> gel leve ;
- les autres verdicts bot (perte journaliere / drawdown) declenchent toujours le kill-switch ;
- reset_anchors efface compteur et gel ;
- reinitialiser le kill-switch (deactivate_kill) ou les ancres remet aussi a zero le max SL
  (bot_consecutive_losses + gel) via un horodatage persiste bot_consec_reset_ts : seules
  les clotures du bot posterieures au reset sont comptees lors des rafraichissements.
"""

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from src.agents.agents import RiskGuardAgent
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


class _DealBroker:
    def __init__(self, account: AccountState, deals=None):
        self._account = account
        self._deals = deals or []

    async def account(self):
        return self._account

    async def positions(self):
        return []

    async def history_deals(self, days=1):
        return list(self._deals)


def _deal(magic, entry, profit, *, commission=0.0, swap=0.0, when=None):
    return SimpleNamespace(
        magic=magic,
        entry=entry,
        profit=profit,
        commission=commission,
        swap=swap,
        time=when if when is not None else datetime.now(timezone.utc).timestamp(),
    )


def _orchestrator(settings, risk, broker):
    orch = BotOrchestrator.__new__(BotOrchestrator)
    orch.s = settings
    orch.risk = risk
    orch.broker = broker
    orch.state = AppState(connected=True)
    orch.bus = _Bus()
    orch._bot_pnl_cache = None
    return orch


def _epoch_today() -> float:
    now = datetime.now(timezone.utc)
    return datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp()


# --- Compteur deductible ------------------------------------------------------


def test_consecutive_score_win_deducts_and_ignores_manual():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    epoch = _epoch_today()
    deals = [
        _deal(MAGIC, "OUT", -10.0, when=epoch + 10),  # SL -> 1
        _deal(MAGIC, "OUT", -10.0, when=epoch + 20),  # SL -> 2
        _deal(MAGIC, "OUT", 25.0, when=epoch + 30),   # gain -> deduit 1 -> 1
        _deal(MAGIC, "OUT", -12.0, when=epoch + 40),  # SL -> 2
        _deal(MAGIC, "OUT", -8.0, when=epoch + 50),   # SL -> 3
        # Manuel posterieur gagnant : ignore (ne deduit pas la serie du bot).
        _deal(0, "OUT", 500.0, when=epoch + 60),
    ]
    orch = _orchestrator(settings, risk, _DealBroker(_account(), deals=deals))
    realized, consecutive = orch._bot_realized_since(deals, epoch, MAGIC)
    assert realized == pytest.approx(-15.0)
    # 5 clotures bot : -10, -10, +25, -12, -8 -> 2 - 1 + 2 = 3 (une serie stricte vaudrait 2).
    assert consecutive == 3

    # Un trade gagnant supplementaire deduit encore le compteur.
    deals.append(_deal(MAGIC, "OUT", 5.0, when=epoch + 70))
    _, consecutive = orch._bot_realized_since(deals, epoch, MAGIC)
    assert consecutive == 2


def test_consecutive_score_floors_at_zero_and_breakeven_neutral():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    epoch = _epoch_today()
    orch = _orchestrator(settings, risk, _DealBroker(_account()))

    # Gains sans perte : plancher a 0.
    _, consecutive = orch._bot_realized_since(
        [_deal(MAGIC, "OUT", 30.0, when=epoch + 10), _deal(MAGIC, "OUT", 20.0, when=epoch + 20)],
        epoch,
        MAGIC,
    )
    assert consecutive == 0

    # Un gain efface une perte mais pas plus ; cloture nulle (net = 0) neutre.
    deals = [
        _deal(MAGIC, "OUT", -10.0, when=epoch + 10),  # SL -> 1
        _deal(MAGIC, "OUT", 2.0, commission=-2.0, when=epoch + 20),  # net 0 -> inchange (1)
        _deal(MAGIC, "OUT", -5.0, when=epoch + 30),   # SL -> 2
        _deal(MAGIC, "OUT", 10.0, when=epoch + 40),   # gain -> 1
        _deal(MAGIC, "OUT", 10.0, when=epoch + 50),   # gain -> 0
        _deal(MAGIC, "OUT", -5.0, when=epoch + 60),   # SL -> 1
    ]
    _, consecutive = orch._bot_realized_since(deals, epoch, MAGIC)
    assert consecutive == 1


def test_orchestrator_refresh_feeds_deductible_counter():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    epoch = _epoch_today()
    deals = [
        _deal(MAGIC, "OUT", -10.0, when=epoch + 10),
        _deal(MAGIC, "OUT", -10.0, when=epoch + 20),
        _deal(MAGIC, "OUT", 15.0, when=epoch + 30),
    ]
    orch = _orchestrator(settings, risk, _DealBroker(_account(), deals=deals))
    risk.update_day(_account())

    async def _run():
        await orch.refresh_state()

    asyncio.run(_run())
    assert risk.bot_consecutive_losses == 1
    assert risk.bot_guard_verdict() is None


# --- Seuil : trading permis sous 4, gele a 4 ---------------------------------


@pytest.mark.asyncio
async def test_evaluate_order_allows_below_threshold_and_blocks_at_threshold():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    account = _account(1000.0)
    risk.update_day(account)
    req = OrderRequest(symbol="EURUSD", side=Side.BUY, volume=0.01, stop_loss_points=150)

    # 3 SL consecutifs : le trading reste permis.
    risk.update_bot_day(-1.0, consecutive_losses=3)
    assert risk.bot_guard_verdict() is None
    dec = await risk.evaluate_order(req, EUR, account, [], margin_estimate=100.0)
    assert dec.allowed is True

    # 4 SL consecutifs : les nouvelles entrees sont bloquees.
    risk.update_bot_day(-1.0, consecutive_losses=4)
    dec = await risk.evaluate_order(req, EUR, account, [], margin_estimate=100.0)
    assert dec.allowed is False
    assert dec.reasons and dec.reasons[0].startswith("bot_max_consecutive_losses")
    assert classify_risk_reason(dec.reasons[0]) == "bot_max_consecutive_losses"

    # Un trade gagnant ramene le compteur a 3 : le trading est de nouveau permis.
    risk.update_bot_day(5.0, consecutive_losses=3)
    dec = await risk.evaluate_order(req, EUR, account, [], margin_estimate=100.0)
    assert dec.allowed is True


# --- RiskGuard : gel sans kill-switch, reprise auto ---------------------------


@pytest.mark.asyncio
async def test_risk_guard_gates_entries_without_kill_switch_then_resumes_on_win(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings(risk_state_path=str(path))
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_bot_day(-40.0, consecutive_losses=4)
    state = _SnapState({"running": True, "paused": False, "kill_switch": False, "account": {"equity": 1000.0, "margin": 0.0}})
    bus = _Bus()
    agent = RiskGuardAgent(risk, state, bus, interval=0.01)
    task = asyncio.create_task(agent.run())
    try:
        for _ in range(100):
            if state.data.get("paused"):
                break
            await asyncio.sleep(0.01)
        # Gel des entrees : pause SANS kill-switch ni arret du bot.
        assert state.data["paused"] is True
        assert risk.bot_loss_gate is True
        assert risk.kill_switch is False and risk.kill_reason is None
        assert state.data["kill_switch"] is False and state.data["running"] is True
        assert any(topic == "risk.guard_pause" and payload["reason"] == "bot_consecutive_losses" for topic, payload in bus.events)
        assert not any(topic == "risk.kill" for topic, _payload in bus.events)
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["kill_switch"] is False

        # Trade gagnant du bot : le compteur redescend a 3 -> reprise automatique.
        risk.update_bot_day(-10.0, consecutive_losses=3)
        for _ in range(100):
            if not state.data.get("paused"):
                break
            await asyncio.sleep(0.01)
        assert state.data["paused"] is False
        assert risk.bot_loss_gate is False
        assert risk.kill_switch is False
        assert any(topic == "risk.guard_cleared" and payload["reason"] == "bot_consecutive_losses" for topic, payload in bus.events)
    finally:
        agent.stop()
        await task


@pytest.mark.asyncio
async def test_risk_guard_gate_releases_after_utc_rollover(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings(risk_state_path=str(path))
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_bot_day(-40.0, consecutive_losses=4)
    risk.bot_loss_gate = True
    state = _SnapState({"running": True, "paused": True, "kill_switch": False, "account": {"equity": 1000.0, "margin": 0.0}})
    bus = _Bus()
    agent = RiskGuardAgent(risk, state, bus, interval=0.01)
    task = asyncio.create_task(agent.run())
    try:
        # Nouvelle journee UTC : ancres et compteur bot remis a zero (sans kill-switch a effacer).
        risk._anchor_date = (datetime.now(timezone.utc).date() - timedelta(days=1))
        assert risk.update_day(account) is True
        assert risk.bot_consecutive_losses == 0
        assert risk.bot_guard_verdict() is None
        for _ in range(100):
            if not state.data.get("paused"):
                break
            await asyncio.sleep(0.01)
        assert state.data["paused"] is False
        assert risk.bot_loss_gate is False
        assert risk.kill_switch is False
        assert any(topic == "risk.guard_cleared" for topic, _payload in bus.events)
    finally:
        agent.stop()
        await task


@pytest.mark.asyncio
async def test_other_bot_verdict_still_triggers_kill_switch_even_with_gate(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings(risk_state_path=str(path))
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_bot_day(-40.0, consecutive_losses=4)
    state = _SnapState({"running": True, "paused": False, "kill_switch": False, "account": {"equity": 1000.0, "margin": 0.0}})
    bus = _Bus()
    agent = RiskGuardAgent(risk, state, bus, interval=0.01)
    task = asyncio.create_task(agent.run())
    try:
        for _ in range(100):
            if state.data.get("paused"):
                break
            await asyncio.sleep(0.01)
        assert risk.kill_switch is False and risk.bot_loss_gate is True
        # La perte journaliere bot (>= 10%) reste un kill-switch, prioritaire sur le gel.
        risk.update_bot_day(-150.0, consecutive_losses=4)
        for _ in range(100):
            if risk.kill_switch:
                break
            await asyncio.sleep(0.01)
        assert risk.kill_switch is True and risk.kill_reason == "bot_daily_loss"
        assert risk.bot_loss_gate is False
        assert state.data["kill_switch"] is True and state.data["running"] is False and state.data["paused"] is True
        assert any(topic == "risk.kill" and payload["reason"] == "bot_daily_loss" for topic, payload in bus.events)
    finally:
        agent.stop()
        await task


def test_reset_anchors_clears_loss_gate():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_bot_day(-40.0, consecutive_losses=4)
    risk.bot_loss_gate = True
    before = time.time()
    risk.reset_anchors(account)
    assert risk.bot_loss_gate is False
    assert risk.bot_consecutive_losses == 0
    assert risk.bot_consec_reset_ts >= before
    assert risk.bot_guard_verdict() is None


# --- Reset du max SL quand on reinitialise le kill-switch ----------------------


def test_deactivate_kill_resets_max_sl_counter_and_gate(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_bot_day(-60.0, consecutive_losses=4)
    risk.bot_loss_gate = True
    risk.activate_kill("bot_consecutive_losses")
    assert risk.bot_guard_verdict() is not None
    before = time.time()
    risk.deactivate_kill()
    assert risk.kill_switch is False and risk.kill_reason is None
    assert risk.bot_consecutive_losses == 0
    assert risk.bot_loss_gate is False
    assert risk.bot_consec_reset_ts >= before
    assert risk.bot_guard_verdict() is None
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_switch"] is False
    assert payload["bot_consec_reset_ts"] >= before


def test_refresh_after_kill_switch_reset_counts_only_new_closes():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    epoch = _epoch_today()
    deals = [_deal(MAGIC, "OUT", -10.0, when=epoch + 10 + i) for i in range(4)]
    orch = _orchestrator(settings, risk, _DealBroker(_account(), deals=deals))
    risk.update_day(_account())

    asyncio.run(orch.refresh_state())
    assert risk.bot_consecutive_losses == 4
    assert risk.bot_guard_verdict() is not None

    # Reset du kill-switch : le max SL est remis a zero et l'historique deja ecoule n'est
    # plus recompte au rafraichissement suivant.
    risk.activate_kill("bot_consecutive_losses")
    risk.deactivate_kill()
    orch._bot_pnl_cache = None
    asyncio.run(orch.refresh_state())
    assert risk.bot_consecutive_losses == 0
    assert risk.bot_guard_verdict() is None

    # Seules les nouvelles clotures du bot comptent : 2 SL -> 2 (< 4, trading permis).
    t = risk.bot_consec_reset_ts
    deals.extend([_deal(MAGIC, "OUT", -5.0, when=t + 1), _deal(MAGIC, "OUT", -5.0, when=t + 2)])
    orch._bot_pnl_cache = None
    asyncio.run(orch.refresh_state())
    assert risk.bot_consecutive_losses == 2
    assert risk.bot_guard_verdict() is None

    # Un gain posterieur au reset deduit : 2 -> 1.
    deals.append(_deal(MAGIC, "OUT", 7.0, when=t + 3))
    orch._bot_pnl_cache = None
    asyncio.run(orch.refresh_state())
    assert risk.bot_consecutive_losses == 1


def test_refresh_after_reset_anchors_clears_max_sl_from_history():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    epoch = _epoch_today()
    deals = [_deal(MAGIC, "OUT", -10.0, when=epoch + 10 + i) for i in range(4)]
    account = _account(1000.0)
    orch = _orchestrator(settings, risk, _DealBroker(account, deals=deals))
    risk.update_day(account)
    asyncio.run(orch.refresh_state())
    assert risk.bot_consecutive_losses == 4

    risk.reset_anchors(account, clear_kill=True)
    orch._bot_pnl_cache = None
    asyncio.run(orch.refresh_state())
    assert risk.bot_consecutive_losses == 0
    assert risk.bot_guard_verdict() is None


def test_consec_reset_ts_persists_and_restores(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    risk.activate_kill("bot_consecutive_losses")
    risk.deactivate_kill()
    ts = risk.bot_consec_reset_ts
    assert ts > 0
    again = RiskManager(settings, state_path=str(path))
    assert again.kill_switch is False
    again.update_day(account)
    assert again.bot_consec_reset_ts == pytest.approx(ts)


def test_consec_reset_ts_invalid_fails_closed(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["bot_consec_reset_ts"] = -5
    path.write_text(json.dumps(payload), encoding="utf-8")
    bad = RiskManager(settings, state_path=str(path))
    assert bad._state_error is True
    assert bad.update_day(account) is False


# --- Reset cible du compteur SL consecutifs (sans kill-switch) -----------------


def test_reset_consecutive_losses_clears_gate_without_touching_anchors_or_kill(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_day(_account(950.0))
    risk.update_bot_day(-60.0, consecutive_losses=6)
    risk.bot_loss_gate = True
    start_before = risk.day_start_equity
    peak_before = risk.peak_equity
    before = time.time()

    out = risk.reset_consecutive_losses()

    assert out["bot_consecutive_losses"] == 0
    assert out["bot_loss_gate"] is False
    assert out["bot_consec_reset_ts"] >= before
    assert out["kill_switch"] is False
    assert risk.bot_consecutive_losses == 0
    assert risk.bot_loss_gate is False
    assert risk.bot_consec_reset_ts >= before
    assert risk.bot_guard_verdict() is None
    # Les ancres et le kill-switch ne sont pas modifies par ce reset cible.
    assert risk.day_start_equity == start_before
    assert risk.peak_equity == peak_before
    assert risk.kill_switch is False and risk.kill_reason is None
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["bot_consec_reset_ts"] >= before
    assert payload["day_start_equity"] == start_before
    assert payload["peak_equity"] == peak_before


def test_reset_consecutive_losses_keeps_active_kill_switch(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=str(path))
    risk.update_day(_account(1000.0))
    risk.update_bot_day(-60.0, consecutive_losses=6)
    risk.bot_loss_gate = True
    risk.activate_kill("bot_consecutive_losses")

    out = risk.reset_consecutive_losses()

    assert out["bot_consecutive_losses"] == 0
    assert out["bot_loss_gate"] is False
    assert out["kill_switch"] is True
    assert risk.kill_switch is True
    assert risk.kill_reason == "bot_consecutive_losses"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kill_switch"] is True
    assert payload["kill_reason"] == "bot_consecutive_losses"


def test_refresh_after_targeted_consecutive_reset_counts_only_new_closes():
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=None)
    epoch = _epoch_today()
    deals = [_deal(MAGIC, "OUT", -10.0, when=epoch + 10 + i) for i in range(4)]
    account = _account()
    orch = _orchestrator(settings, risk, _DealBroker(account, deals=deals))
    risk.update_day(account)
    asyncio.run(orch.refresh_state())
    assert risk.bot_consecutive_losses == 4
    assert risk.bot_guard_verdict() is not None

    risk.reset_consecutive_losses()
    asyncio.run(orch.refresh_state())
    assert risk.bot_consecutive_losses == 0
    assert risk.bot_guard_verdict() is None

    t = risk.bot_consec_reset_ts
    deals.extend([_deal(MAGIC, "OUT", -5.0, when=t + 1), _deal(MAGIC, "OUT", -5.0, when=t + 2)])
    orch._bot_pnl_cache = None
    asyncio.run(orch.refresh_state())
    assert risk.bot_consecutive_losses == 2
    assert risk.bot_guard_verdict() is None


def test_reset_consecutive_losses_persists_and_restores_reset_ts(tmp_path):
    path = tmp_path / "risk.json"
    settings = _guard_settings()
    risk = RiskManager(settings, state_path=str(path))
    account = _account(1000.0)
    risk.update_day(account)
    risk.update_bot_day(-60.0, consecutive_losses=6)
    risk.bot_loss_gate = True
    ts = risk.reset_consecutive_losses()["bot_consec_reset_ts"]

    again = RiskManager(settings, state_path=str(path))
    again.update_day(account)
    assert again.bot_consec_reset_ts == pytest.approx(ts)
    assert again.bot_consecutive_losses == 0
    assert again.bot_loss_gate is False


def test_account_key_normalizes_currency_and_restores_blank_currency_state(tmp_path):
    usd = _account(1000.0)
    usd_key = RiskManager._account_key(usd)
    for raw in ("", "   ", "usd", " USD "):
        blank = SimpleNamespace(
            login=usd.login,
            server=usd.server,
            currency=raw,
            trade_mode=usd.trade_mode,
            is_cent=usd.is_cent,
        )
        assert RiskManager._account_key(blank) == usd_key

    path = tmp_path / "risk.json"
    settings = _guard_settings()
    first = RiskManager(settings, state_path=str(path))
    first.update_day(usd)
    assert first.day_start_equity == 1000.0

    # Apres redemarrage, un snapshot dont la devise est videe transitoirement doit
    # retrouver l'etat persiste (meme cle de compte) au lieu de repartir de zero.
    blank_account = _account(900.0)
    blank_account.currency = ""
    restored = RiskManager(settings, state_path=str(path))
    assert restored.update_day(blank_account) is False
    assert restored._state_error is False
    assert restored.day_start_equity == 1000.0
