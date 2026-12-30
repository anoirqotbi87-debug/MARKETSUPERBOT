"""Tests de l'etape « debloquer » : politique lot minimum plafonnee, ADX, session, spreads.

1. Sizing (``RISK_MIN_LOT_MAX_PCT``) : strictement neutre tant qu'il vaut 0 (defaut,
   comportement live inchange). Actif, quand le budget (% equity) ne suffit pas pour
   le lot minimum du broker, le lot minimum est accepte tant que sa perte stressee
   (SL + spread + gap + commission) reste sous le plafond % equity ; sinon refus
   explicite ``min_lot_risk_exceeds_cap`` (classe ``risk_budget``). Le plafond
   ``max_strategy_lots`` et la priorite de ``allow_min_lot_override`` sont conserves.
2. Configuration generee par le lanceur Windows (etape 1 du plan scalper) : session
   0 -> 24, ADX 20 -> 15, plafonds de spread par classe (FX 20 / metaux 300 / crypto
   700), ``RISK_MIN_LOT_MAX_PCT=1.6`` — tous les garde-fous restent actifs.
"""
from __future__ import annotations

import pytest

from desktop import launcher
from src.core.cent import CentConverter
from src.core.config import Settings
from src.core.models import AccountState, OrderRequest, Side, SymbolSpec, TradeMode
from src.core.scanner import classify_risk_reason
from src.risk.manager import RiskManager

TOKEN = "T" * 43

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
# 0.01 lot => perte nominale 13,29 USD (ordre de grandeur XAUUSD du rapport).
GOLD = SymbolSpec(
    symbol="XAUUSD",
    base_symbol="XAUUSD",
    digits=2,
    point=0.01,
    volume_min=0.01,
    volume_max=50,
    volume_step=0.01,
    trade_contract_size=100,
    stops_level=0,
    spread_points=10,
    trade_tick_value=1.0,
    trade_tick_size=0.01,
)


def _account(equity: float = 200.0) -> AccountState:
    return AccountState(
        currency="USD",
        trade_mode=TradeMode.DEMO,
        balance=equity,
        equity=equity,
        margin_free=equity,
        is_cent=False,
        connected=True,
    )


def _eur_req(sl: int = 150, tp: int = 300) -> OrderRequest:
    return OrderRequest(
        symbol="EURUSD",
        side=Side.BUY,
        volume=0.01,
        stop_loss_points=sl,
        take_profit_points=tp,
        entry_price=1.085,
    )


def _gold_req() -> OrderRequest:
    return OrderRequest(
        symbol="XAUUSD",
        side=Side.BUY,
        volume=0.01,
        stop_loss_points=1329,
        take_profit_points=2658,
        entry_price=2040.0,
    )


# --- Sizing : politique lot minimum plafonnee ---------------------------------


def test_min_lot_policy_is_neutral_by_default():
    assert Settings(_env_file=None).risk_min_lot_max_pct == 0.0
    rm = RiskManager(Settings(_env_file=None))
    assert rm._min_lot_risk_cap(_account(), CentConverter("USD")) == 0.0
    assert rm._min_lot_risk_cap(_account(0.0), CentConverter("USD")) == 0.0
    rm2 = RiskManager(Settings(_env_file=None, risk_min_lot_max_pct=1.6))
    assert rm2._min_lot_risk_cap(_account(200.0), CentConverter("USD")) == pytest.approx(3.2)


@pytest.mark.asyncio
async def test_default_behaviour_still_rejects_below_min_without_policy():
    rm = RiskManager(Settings(_env_file=None))
    # Budget 0,5 % de 200 = 1,00 USD ; lot minimum = 1,50 USD nominal (1,56 stresse).
    dec = await rm.evaluate_order(_eur_req(), EUR, _account(200.0), [], margin_estimate=20.0, spread_points=6)
    assert not dec.allowed
    assert dec.reasons[0].startswith("volume_below_min")
    assert "raw=0.0067" in dec.reasons[0]
    assert dec.volume == 0.0


@pytest.mark.asyncio
async def test_min_lot_policy_allows_min_lot_within_cap():
    rm = RiskManager(Settings(_env_file=None, risk_min_lot_max_pct=1.6))
    # Plafond 1,6 % de 200 = 3,20 USD >= 1,56 USD stresse du lot minimum.
    dec = await rm.evaluate_order(_eur_req(), EUR, _account(200.0), [], margin_estimate=20.0, spread_points=6)
    assert dec.allowed
    assert dec.volume == 0.01
    assert dec.reasons[0] == "ok"
    assert "min_lot_policy=true" in dec.reasons[1]
    assert "cap=3.20" in dec.reasons[1] and "stressed=1.56" in dec.reasons[1]
    # Le budget nominal affiche reste le budget configure (0,5 % = 1,00).
    assert dec.risk_amount == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_min_lot_policy_rejects_when_stressed_loss_exceeds_cap():
    rm = RiskManager(Settings(_env_file=None, risk_min_lot_max_pct=0.5))
    # Plafond 0,5 % de 200 = 1,00 USD < 1,56 USD stresse du lot minimum.
    dec = await rm.evaluate_order(_eur_req(), EUR, _account(200.0), [], margin_estimate=20.0, spread_points=6)
    assert not dec.allowed
    assert dec.reasons[0].startswith("min_lot_risk_exceeds_cap")
    assert "stressed=1.56" in dec.reasons[0] and "cap=1.00" in dec.reasons[0]
    assert dec.volume == 0.01
    # Classe par le scanner/dashboard comme un refus de budget de risque.
    assert classify_risk_reason(dec.reasons[0]) == "risk_budget"


@pytest.mark.asyncio
async def test_min_lot_policy_keeps_gold_out_at_small_equity():
    rm = RiskManager(Settings(_env_file=None, risk_min_lot_max_pct=1.6))
    # XAUUSD : 13,29 USD + spread 0,10 = 13,39 USD stresse >> plafond 3,20 USD.
    dec = await rm.evaluate_order(_gold_req(), GOLD, _account(200.0), [], margin_estimate=20.0, spread_points=10)
    assert not dec.allowed
    assert dec.reasons[0].startswith("min_lot_risk_exceeds_cap")
    assert "cap=3.20" in dec.reasons[0]
    # Avec une equity suffisante (1 000 USD => plafond 16,00 USD), le lot minimum passe.
    dec2 = await rm.evaluate_order(_gold_req(), GOLD, _account(1000.0), [], margin_estimate=20.0, spread_points=10)
    assert dec2.allowed and dec2.volume == 0.01
    assert "min_lot_policy=true" in dec2.reasons[1]


@pytest.mark.asyncio
async def test_min_lot_policy_respects_strategy_cap():
    rm = RiskManager(Settings(_env_file=None, risk_min_lot_max_pct=1.6, max_strategy_lots=0.001))
    dec = await rm.evaluate_order(_eur_req(), EUR, _account(200.0), [], margin_estimate=20.0, spread_points=6)
    assert not dec.allowed
    assert any("min_lot_exceeds_strategy_cap" in r for r in dec.reasons)


@pytest.mark.asyncio
async def test_allow_min_lot_override_keeps_strict_budget_precedence():
    # La regle historique reste prioritaire : lot minimum seulement s'il tient dans le
    # budget nominal, meme si le plafond lot minimum est renseigne.
    rm = RiskManager(Settings(_env_file=None, allow_min_lot_override=True, risk_min_lot_max_pct=1.6))
    dec = await rm.evaluate_order(_eur_req(), EUR, _account(200.0), [], margin_estimate=20.0, spread_points=6)
    assert not dec.allowed
    assert dec.reasons == ["min_lot_risk_exceeds_budget"]


@pytest.mark.asyncio
async def test_min_lot_policy_leaves_standard_sizing_untouched():
    rm = RiskManager(Settings(_env_file=None, risk_min_lot_max_pct=1.6))
    # Equity 10 000 => budget 50 USD : sizing normal, plafonne par max_strategy_lots.
    dec = await rm.evaluate_order(_eur_req(), EUR, _account(10000.0), [], margin_estimate=20.0, spread_points=6)
    assert dec.allowed
    assert dec.volume == 0.10
    assert dec.risk_amount == pytest.approx(50.0)
    assert "min_lot_policy" not in dec.reasons[1]
    assert "raw=0.3333" in dec.reasons[1]


def test_min_lot_policy_bounds_are_validated():
    assert Settings(_env_file=None, risk_min_lot_max_pct=10.0).risk_min_lot_max_pct == 10.0
    with pytest.raises(Exception):
        Settings(_env_file=None, risk_min_lot_max_pct=-0.1)
    with pytest.raises(Exception):
        Settings(_env_file=None, risk_min_lot_max_pct=10.1)


# --- Configuration generee par le lanceur (etape 1 du plan scalper) -----------


def _parse(env_text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in env_text.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.strip()] = value.strip()
    return result


@pytest.mark.parametrize("mode", ["simulation", "real"])
def test_launcher_env_unlocks_adx_session_spreads_and_sizing(mode):
    env = _parse(launcher.build_env_text(mode, 8000, TOKEN, None))
    assert env["SIGNAL_SESSION_START_HOUR"] == "0"
    assert env["SIGNAL_SESSION_END_HOUR"] == "24"
    assert env["SIGNAL_ADX_MIN"] == "15"
    assert env["MAX_SPREAD_POINTS"] == "20"
    assert env["MAX_SPREAD_POINTS_METALS"] == "300"
    assert env["MAX_SPREAD_POINTS_CRYPTO"] == "700"
    assert env["RISK_PER_TRADE_PCT"] == "0.5"
    assert env["ALLOW_MIN_LOT_OVERRIDE"] == "false"
    assert env["RISK_MIN_LOT_MAX_PCT"] == "1.6"


def test_launcher_env_keeps_all_guardrails(tmp_path, monkeypatch):
    for key in (
        "SIGNAL_ADX_MIN",
        "SIGNAL_SESSION_START_HOUR",
        "SIGNAL_SESSION_END_HOUR",
        "SIGNAL_H1_TREND_FILTER",
        "MAX_SPREAD_POINTS",
        "MAX_SPREAD_POINTS_METALS",
        "MAX_SPREAD_POINTS_CRYPTO",
        "RISK_PER_TRADE_PCT",
        "ALLOW_MIN_LOT_OVERRIDE",
        "RISK_MIN_LOT_MAX_PCT",
        "RISK_BOT_GUARD_ENABLED",
        "LOSS_COOLDOWN_MINUTES",
        "MAX_OPEN_POSITIONS_AUTO",
        "MAX_TOTAL_LOTS",
        "MAX_STRATEGY_LOTS",
    ):
        monkeypatch.delenv(key, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(launcher.build_env_text("real", 8000, TOKEN, None), encoding="utf-8")
    s = Settings(_env_file=str(env_file))

    assert (s.signal_session_start_hour, s.signal_session_end_hour) == (0, 24)
    assert s.signal_adx_min == 15.0
    assert s.max_spread_for_symbol("EURUSD") == 20
    assert s.max_spread_for_symbol("XAUUSD") == 300
    assert s.max_spread_for_symbol("BTCUSD") == 700
    assert s.risk_per_trade_pct == 0.5
    assert s.risk_min_lot_max_pct == 1.6
    assert s.allow_min_lot_override is False
    # Garde-fous inchanges (kill-switch, RiskGuard bot/compte, H1, cooldown, limites).
    assert s.risk_bot_guard_enabled is True
    assert s.risk_bot_max_daily_loss_pct == 10.0
    assert s.risk_bot_max_drawdown_pct == 20.0
    assert s.risk_bot_max_consecutive_losses == 4
    assert s.account_kill_margin_level_pct == 200.0
    assert s.account_kill_equity_drop_pct == 50.0
    assert s.signal_h1_trend_filter is True
    assert s.loss_cooldown_minutes == 15
    assert s.max_open_positions_auto is True and s.max_positions_per_symbol == 3
    assert s.max_total_lots == 0.75 and s.max_strategy_lots == 0.10
    assert s.signal_max_spread_atr_pct == 0.0
