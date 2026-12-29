"""Tests du lanceur Windows / installeur (desktop/launcher.py) et de la resolution du dashboard.

Aucun test ne lance l'interface Tk, le navigateur ni un vrai serveur : seules les fonctions
pures de configuration, de generation .env et de resolution de chemins sont verifiees.
"""
from __future__ import annotations

import os
import socket
from pathlib import Path

import pytest

from desktop import launcher
from src.core.config import Settings


TOKEN = "T" * 43


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Neutralise les variables d'environnement qui prendraient le pas sur le .env."""
    for key in launcher.MANAGED_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key in (
        "SYMBOLS",
        "SIGNAL_ENGINE_MODE",
        "RISK_BOT_GUARD_ENABLED",
        "MAX_OPEN_POSITIONS",
        "MT5_TIMEOUT_MS",
        "EXNESS_SYMBOL_SUFFIX",
        "REAL_CENT_MAX_LOT",
        "LOG_FILE",
        "LOG_LEVEL",
        "MAGIC_NUMBER",
        "RISK_STATE_PATH",
        "ML_MODEL_PATH",
        "API_HOST",
    ):
        monkeypatch.delenv(key, raising=False)


def _parse(env_text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in env_text.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.strip()] = value.strip()
    return result


# --------------------------------------------------------------------------- generation .env
def test_build_env_text_simulation_is_safe():
    env = _parse(launcher.build_env_text("simulation", 8000, TOKEN, None))
    assert env["MSB_LAUNCH_MODE"] == "simulation"
    assert env["USE_FAKE_BROKER"] == "true"
    assert env["DRY_RUN"] == "true"
    assert env["ALLOW_LIVE_TRADING"] == "false"
    assert env["ALLOW_REAL_CENT_TRADING"] == "false"
    assert env["API_ACCESS_TOKEN"] == TOKEN
    assert env["API_HOST"] == "127.0.0.1"
    assert env["API_PORT"] == "8000"


def test_build_env_text_real_enables_mt5_with_guards():
    env = _parse(launcher.build_env_text("real", 8003, TOKEN, r"D:\MT5\terminal64.exe"))
    assert env["MSB_LAUNCH_MODE"] == "real"
    assert env["USE_FAKE_BROKER"] == "false"
    assert env["DRY_RUN"] == "false"
    assert env["ALLOW_LIVE_TRADING"] == "true"
    assert env["ALLOW_REAL_CENT_TRADING"] == "true"
    assert env["MT5_PATH"] == r"D:\MT5\terminal64.exe"
    assert env["API_PORT"] == "8003"
    # Garde-fous actifs par defaut
    assert env["RISK_BOT_GUARD_ENABLED"] == "true"
    assert env["ACCOUNT_KILL_MARGIN_LEVEL_PCT"] == "200"
    assert env["ACCOUNT_KILL_EQUITY_DROP_PCT"] == "50"
    assert env["RISK_BOT_MAX_CONSECUTIVE_LOSSES"] == "4"
    # Moteur de signaux reellement actif
    assert env["SIGNAL_ENGINE_MODE"] == "ATR_HYBRID"


def test_build_env_text_default_mt5_path_when_missing():
    env = _parse(launcher.build_env_text("real", 8000, TOKEN, None))
    assert env["MT5_PATH"] == launcher.DEFAULT_MT5_PATH


def test_build_env_text_has_no_personal_secrets():
    text = launcher.build_env_text("real", 8000, TOKEN, None)
    keys = _parse(text)
    for forbidden in ("MT5_LOGIN", "MT5_PASSWORD", "MT5_SERVER"):
        assert forbidden not in keys
    assert "MT5_PASSWORD" not in text


def test_build_env_text_rejects_invalid_inputs():
    with pytest.raises(ValueError):
        launcher.build_env_text("paper", 8000, TOKEN, None)
    with pytest.raises(ValueError):
        launcher.build_env_text("simulation", 8000, "short", None)
    with pytest.raises(ValueError):
        launcher.build_env_text("simulation", 8000, "has space" * 6, None)


@pytest.mark.parametrize("mode", ["simulation", "real"])
@pytest.mark.parametrize("port", [8000, 8019])
def test_generated_env_is_loadable_by_settings(tmp_path, mode, port):
    env_file = tmp_path / ".env"
    env_file.write_text(launcher.build_env_text(mode, port, TOKEN, None), encoding="utf-8")
    settings = Settings(_env_file=str(env_file))
    assert settings.api_port == port
    assert settings.api_access_token.get_secret_value() == TOKEN
    assert settings.signal_engine_mode == "ATR_HYBRID"
    assert settings.risk_bot_guard_enabled is True
    assert settings.account_kill_margin_level_pct == 200.0
    assert settings.account_kill_equity_drop_pct == 50.0
    assert settings.dry_run is (mode == "simulation")
    assert settings.allow_real_cent_trading is (mode == "real")
    assert settings.max_open_positions == 3
    symbols = settings.symbols.split(",")
    assert len(symbols) == 9
    assert {"EURUSD", "XAUUSD", "BTCUSD"} <= set(symbols)


def test_generated_env_keys_all_exist_in_settings():
    fields = set(Settings.model_fields)
    keys = _parse(launcher.build_env_text("real", 8000, TOKEN, None)).keys()
    unknown = [k for k in keys if k not in fields and k not in {f.upper() for f in fields} and not k.startswith("MSB_")]
    assert unknown == []


# --------------------------------------------------------------------------- jeton / mode / prepare_env
def test_valid_token_rules():
    assert launcher.valid_token(TOKEN)
    assert not launcher.valid_token(None)
    assert not launcher.valid_token("")
    assert not launcher.valid_token("x" * 31)
    assert not launcher.valid_token("x" * 20 + " " + "y" * 20)


def test_read_launch_mode():
    assert launcher.read_launch_mode(None) is None
    assert launcher.read_launch_mode("") is None
    assert launcher.read_launch_mode("MSB_LAUNCH_MODE=real\n") == "real"
    assert launcher.read_launch_mode("MSB_LAUNCH_MODE=simulation\n") == "simulation"
    assert launcher.read_launch_mode("USE_FAKE_BROKER=true\n") == "simulation"
    assert launcher.read_launch_mode("DRY_RUN=false\n") == "real"
    assert launcher.read_launch_mode("DRY_RUN=true\n") is None


def test_prepare_env_creates_valid_token_and_preserves_it(tmp_path):
    env_path = launcher.prepare_env(tmp_path, "simulation", 8000, None)
    first = env_path.read_text(encoding="utf-8")
    token = _parse(first)["API_ACCESS_TOKEN"]
    assert launcher.valid_token(token)

    # Un deuxieme passage (changement de mode) conserve le jeton local deja genere.
    launcher.prepare_env(tmp_path, "real", 8001, None)
    second = _parse(env_path.read_text(encoding="utf-8"))
    assert second["API_ACCESS_TOKEN"] == token
    assert second["MSB_LAUNCH_MODE"] == "real"
    assert second["API_PORT"] == "8001"


def test_prepare_env_replaces_invalid_token(tmp_path):
    (tmp_path / ".env").write_text("API_ACCESS_TOKEN=too_short\nMSB_LAUNCH_MODE=real\n", encoding="utf-8")
    env_path = launcher.prepare_env(tmp_path, "simulation", 8000, None)
    token = _parse(env_path.read_text(encoding="utf-8"))["API_ACCESS_TOKEN"]
    assert launcher.valid_token(token)
    assert token != "too_short"


# --------------------------------------------------------------------------- chemins / MT5 / ports
def test_find_frontend_dir_without_bundle(tmp_path, monkeypatch):
    dist = tmp_path / "frontend" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.delattr(launcher.sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(launcher, "repo_root", lambda: tmp_path)
    assert launcher.find_frontend_dir() == dist


def test_find_frontend_dir_prefers_bundle(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    (bundle / "frontend_dist").mkdir(parents=True)
    (bundle / "frontend_dist" / "index.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setattr(launcher.sys, "_MEIPASS", str(bundle), raising=False)
    assert launcher.find_frontend_dir() == bundle / "frontend_dist"


def test_resolve_frontend_dir_env_override(tmp_path, monkeypatch):
    from src.api.app import _resolve_frontend_dir

    override = tmp_path / "dist-custom"
    override.mkdir()
    (override / "index.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setenv("MSB_FRONTEND_DIR", str(override))
    assert _resolve_frontend_dir() == override


def test_detect_mt5_path_finds_preferred_file(tmp_path):
    terminal = tmp_path / "terminal64.exe"
    terminal.write_bytes(b"MZ")
    assert launcher.detect_mt5_path(str(terminal)) == str(terminal)


def test_detect_mt5_path_missing_preferred_on_ci(tmp_path, monkeypatch):
    monkeypatch.delenv("MT5_PATH", raising=False)
    missing = tmp_path / "nope" / "terminal64.exe"
    found = launcher.detect_mt5_path(str(missing))
    # Sur un poste avec MT5 installe, la detection peut trouver un autre chemin ;
    # sur CI (Linux/Windows sans MT5), aucun chemin n'existe.
    if found is not None:
        assert Path(found).is_file()
    else:
        assert found is None


def test_port_is_free_and_pick_port_skips_used_port():
    held = None
    for candidate in range(8000, 8020):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", candidate))
            sock.listen(1)
        except OSError:
            sock.close()
            continue
        held = (candidate, sock)
        break
    if held is None:
        pytest.skip("aucun port local libre entre 8000 et 8019")
    used_port, holder = held
    try:
        assert launcher.port_is_free(used_port) is False
        picked = launcher.pick_port(used_port)
        assert picked != used_port
        assert 8000 <= picked <= 8019
    finally:
        holder.close()
    assert launcher.port_is_free(used_port) is True


def test_default_data_dir_uses_localappdata(monkeypatch, tmp_path):
    monkeypatch.delenv("MSB_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert launcher.default_data_dir() == tmp_path / "MarketSuperBot"
    monkeypatch.setenv("MSB_DATA_DIR", str(tmp_path / "custom"))
    assert launcher.default_data_dir() == tmp_path / "custom"


def test_build_parser_defaults_and_flags():
    args = launcher.build_parser().parse_args([])
    assert args.mode is None
    assert args.data_dir is None
    assert args.port is None
    assert args.no_browser is False
    assert args.no_gui is False
    assert args.check is False

    args = launcher.build_parser().parse_args(
        ["--mode", "simulation", "--no-gui", "--no-browser", "--port", "8765", "--data-dir", "x", "--check"]
    )
    assert args.mode == "simulation"
    assert args.no_gui and args.no_browser and args.check
    assert args.port == 8765
    assert args.data_dir == "x"


def test_managed_env_keys_cover_generated_mode_flags():
    keys = set(_parse(launcher.build_env_text("real", 8000, TOKEN, None)))
    assert set(launcher.MANAGED_ENV_KEYS) <= keys


def test_main_check_writes_json(tmp_path, monkeypatch):
    import json

    out = tmp_path / "check.json"
    monkeypatch.delenv("MSB_FRONTEND_DIR", raising=False)
    # _run_check fait os.chdir(data_dir) : monkeypatch.chdir restaure le cwd du depot apres le test.
    monkeypatch.chdir(os.getcwd())
    rc = launcher.main(["--check", "--data-dir", str(tmp_path / "data"), "--check-json", str(out)])
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["app"] == launcher.APP_NAME
    assert payload["data_dir"] == str((tmp_path / "data").resolve())
    assert isinstance(payload["frontend_ok"], bool)
    assert isinstance(payload["imports_ok"], bool)
    # Le code de sortie reflete exactement l'etat du bundle.
    assert rc == (0 if payload["frontend_ok"] and payload["imports_ok"] else 1)
    # Le repertoire de travail ne doit pas fuiter hors du dossier de donnees de test.
    assert os.getcwd() == str((tmp_path / "data").resolve())
