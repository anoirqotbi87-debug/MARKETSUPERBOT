"""Profil d'essai 15 jours (31/12/2026 -> 15/01/2027) genere par le lanceur.

Le lot reste conservateur : ADX 20 (valide par le backtest combine 24 h), une seule
position par symbole et plafond spread crypto 500 pts. Aucun garde-fou de risque
n'est releve ; le reste du template (H1, SL 2,5 ATR, TP 3,0, session 0-24, ML 0,62)
est conserve.
"""
from __future__ import annotations

import pytest

from desktop import launcher
from src.core.config import Settings


TOKEN = "T" * 43


def _parse(env_text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in env_text.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.strip()] = value.strip()
    return result


@pytest.mark.parametrize("mode", ["simulation", "real"])
def test_launcher_trial_profile_values(mode):
    env = _parse(launcher.build_env_text(mode, 8000, TOKEN, None))
    assert env["SIGNAL_ADX_MIN"] == "20"
    assert env["MAX_POSITIONS_PER_SYMBOL"] == "1"
    assert env["MAX_SPREAD_POINTS_CRYPTO"] == "500"
    # Parametres conserves pendant l'essai.
    assert env["SIGNAL_H1_TREND_FILTER"] == "true"
    assert env["SIGNAL_ATR_SL_MULT"] == "2.5"
    assert env["SIGNAL_ATR_TP_MULT"] == "3.0"
    assert env["SIGNAL_SESSION_START_HOUR"] == "0"
    assert env["SIGNAL_SESSION_END_HOUR"] == "24"
    assert env["ML_THRESHOLD"] == "0.62"
    assert env["MAX_SPREAD_POINTS"] == "20"
    assert env["MAX_SPREAD_POINTS_METALS"] == "300"
    # Garde-fous inchanges.
    assert env["RISK_PER_TRADE_PCT"] == "0.5"
    assert env["RISK_BOT_MAX_DAILY_LOSS_PCT"] == "10"
    assert env["RISK_BOT_MAX_DRAWDOWN_PCT"] == "20"
    assert env["RISK_BOT_MAX_CONSECUTIVE_LOSSES"] == "4"
    assert env["LOSS_COOLDOWN_MINUTES"] == "15"
    assert env["ALLOW_MIN_LOT_OVERRIDE"] == "false"


def test_trial_profile_loads_in_settings(tmp_path, monkeypatch):
    for key in (
        "SIGNAL_ADX_MIN",
        "SIGNAL_H1_TREND_FILTER",
        "SIGNAL_ATR_SL_MULT",
        "SIGNAL_ATR_TP_MULT",
        "SIGNAL_SESSION_START_HOUR",
        "SIGNAL_SESSION_END_HOUR",
        "ML_THRESHOLD",
        "MAX_POSITIONS_PER_SYMBOL",
        "MAX_SPREAD_POINTS",
        "MAX_SPREAD_POINTS_METALS",
        "MAX_SPREAD_POINTS_CRYPTO",
    ):
        monkeypatch.delenv(key, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(launcher.build_env_text("real", 8000, TOKEN, None), encoding="utf-8")
    s = Settings(_env_file=str(env_file))
    assert s.signal_adx_min == 20.0
    assert s.max_positions_per_symbol == 1
    assert s.max_spread_for_symbol("BTCUSD") == 500
    assert s.signal_h1_trend_filter is True
    assert s.signal_atr_sl_mult == 2.5
    assert s.signal_atr_tp_mult == 3.0
    assert (s.signal_session_start_hour, s.signal_session_end_hour) == (0, 24)
    assert s.ml_threshold == 0.62
