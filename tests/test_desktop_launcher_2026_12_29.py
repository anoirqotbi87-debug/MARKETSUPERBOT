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
        "MSB_UI_LANG",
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


# --------------------------------------------------------------------------- bilingue FR / EN + logo
def test_normalize_lang_accepts_aliases():
    assert launcher.normalize_lang("fr") == "fr"
    assert launcher.normalize_lang("FR-fr") == "fr"
    assert launcher.normalize_lang("french") == "fr"
    assert launcher.normalize_lang("français") == "fr"
    assert launcher.normalize_lang("en") == "en"
    assert launcher.normalize_lang("en-US") == "en"
    assert launcher.normalize_lang("english") == "en"
    assert launcher.normalize_lang("de") is None
    assert launcher.normalize_lang("") is None
    assert launcher.normalize_lang(None) is None


def test_language_file_roundtrip_and_no_overwrite(tmp_path):
    assert launcher.read_language_file(tmp_path) is None
    assert launcher.write_language_file(tmp_path, "en") is True
    assert (tmp_path / "language.txt").read_text(encoding="utf-8") == "en\n"
    assert launcher.read_language_file(tmp_path) == "en"
    # overwrite=False (comportement installeur) : un choix existant n'est jamais ecrase
    assert launcher.write_language_file(tmp_path, "fr", overwrite=False) is False
    assert launcher.read_language_file(tmp_path) == "en"
    assert launcher.write_language_file(tmp_path, "fr") is True
    assert launcher.read_language_file(tmp_path) == "fr"
    # langue invalide refusee
    assert launcher.write_language_file(tmp_path, "de") is False
    assert launcher.read_language_file(tmp_path) == "fr"
    # fichier corrompu -> None (retour a la detection systeme)
    (tmp_path / "language.txt").write_text("klingon\n", encoding="utf-8")
    assert launcher.read_language_file(tmp_path) is None


def test_resolve_ui_language_precedence(tmp_path):
    # 1) --lang gagne sur tout
    launcher.write_language_file(tmp_path, "en")
    assert launcher.resolve_ui_language("fr", tmp_path, env={"MSB_UI_LANG": "en"}, system_lang="en") == "fr"
    # 2) variable d'environnement MSB_UI_LANG
    assert launcher.resolve_ui_language(None, tmp_path, env={"MSB_UI_LANG": "fr"}, system_lang="en") == "fr"
    # 3) language.txt (ecrit par l'installeur / le bouton FR-EN)
    assert launcher.resolve_ui_language(None, tmp_path, env={}, system_lang="fr") == "en"
    # 4) langue systeme si aucun fichier
    empty = tmp_path / "vide"
    assert launcher.resolve_ui_language(None, empty, env={}, system_lang="en-US") == "en"
    assert launcher.resolve_ui_language(None, empty, env={}, system_lang="fr-FR") == "fr"
    # 5) defaut : langue de l'OS (fr ou en uniquement)
    assert launcher.resolve_ui_language(None, None, env={}) in launcher.SUPPORTED_LANGS


def test_dashboard_url_carries_language():
    assert launcher.dashboard_url(8000) == "http://127.0.0.1:8000/"
    assert launcher.dashboard_url(8000, "en") == "http://127.0.0.1:8000/?lang=en"
    assert launcher.dashboard_url(8000, "fr-FR") == "http://127.0.0.1:8000/?lang=fr"
    assert launcher.dashboard_url(8765, "xx") == "http://127.0.0.1:8765/"


def test_ui_translations_fr_en_are_complete_and_consistent():
    fr = launcher.TRANSLATIONS["fr"]
    en = launcher.TRANSLATIONS["en"]
    assert set(fr) == set(en)
    assert len(fr) >= 20
    assert all(fr[k].strip() for k in fr)
    assert all(en[k].strip() for k in en)
    # memes placeholders {x} dans les deux langues
    import re

    for key in fr:
        assert set(re.findall(r"\{(\w+)\}", fr[key])) == set(re.findall(r"\{(\w+)\}", en[key])), key
    # ui_text : substitution + repli
    assert launcher.ui_text("en", "err_start", err="boom").endswith("boom")
    assert "boom" in launcher.ui_text("fr", "err_start", err="boom")
    assert launcher.ui_text("de", "btn_open") == fr["btn_open"]
    assert launcher.ui_text("en", "btn_open") == en["btn_open"]
    assert launcher.ui_text("en", "cle_inconnue") == "cle_inconnue"


def test_parser_supports_lang_flag():
    assert launcher.build_parser().parse_args([]).lang is None
    args = launcher.build_parser().parse_args(["--lang", "en"])
    assert args.lang == "en"
    with pytest.raises(SystemExit):
        launcher.build_parser().parse_args(["--lang", "de"])


def test_installer_writes_language_and_uses_logo():
    iss = (Path(launcher.__file__).resolve().parent / "installer.iss").read_text(encoding="utf-8")
    assert 'MyAppVersion "1.5.3"' in iss
    assert "SetupIconFile=assets\\logo.ico" in iss
    assert "UninstallDisplayIcon" in iss
    assert "language.txt" in iss
    assert "ssPostInstall" in iss
    assert "{language}" in iss
    assert "UninstallShortcut" in iss
    assert (Path(launcher.__file__).resolve().parent / "assets" / "logo.ico").is_file()


def test_spec_embeds_logo_assets():
    spec = (Path(launcher.__file__).resolve().parent / "marketsuperbot.spec").read_text(encoding="utf-8")
    assert '"assets"' in spec
    assert 'icon=str(ROOT / "desktop" / "assets" / "logo.ico")' in spec


def test_check_reports_ui_language(tmp_path, monkeypatch):
    import json

    out = tmp_path / "check_en.json"
    monkeypatch.delenv("MSB_FRONTEND_DIR", raising=False)
    monkeypatch.chdir(os.getcwd())
    launcher.main(["--check", "--lang", "en", "--data-dir", str(tmp_path / "data"), "--check-json", str(out)])
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["version"] == "1.5.3"
    assert payload["ui_language"] == "en"
    assert "assets_ok" in payload


# --------------------------------------------------------------------------- choix du mode (v1.1.1)
def test_gui_never_autostarts_saved_mode():
    """La fenetre Tk affiche toujours l'assistant : aucun demarrage automatique depuis .env."""
    import inspect

    src = inspect.getsource(launcher._run_gui)
    assert "saved_mode" not in src
    assert "root.after(150" not in src
    assert '"mode": None' in src
    # le seul appel automatique a start_mode a disparu : start_mode n'est appele que par les boutons
    assert src.count("start_mode(") == 3  # def + choose_simulation + choose_real


def test_headless_defaults_to_simulation_even_if_env_says_real():
    assert launcher.resolve_headless_mode(None) == "simulation"
    assert launcher.resolve_headless_mode("") == "simulation"
    assert launcher.resolve_headless_mode("n'importe quoi") == "simulation"
    assert launcher.resolve_headless_mode("simulation") == "simulation"
    assert launcher.resolve_headless_mode("real") == "real"
    # un .env qui contient MSB_LAUNCH_MODE=real ne force jamais le mode sans interface
    import argparse

    captured: dict[str, object] = {}

    def fake_configure(data_dir, mode, port, mt5_path):
        captured["mode"] = mode
        raise RuntimeError("stop")

    original = launcher._configure_environment
    launcher._configure_environment = fake_configure
    try:
        with pytest.raises(RuntimeError):
            launcher._run_headless(Path("."), argparse.Namespace(mode=None, port=8799))
    finally:
        launcher._configure_environment = original
    assert captured["mode"] == "simulation"


def test_gui_failure_is_reported_not_silently_headless(monkeypatch, tmp_path):
    import inspect

    src = inspect.getsource(launcher.main)
    assert "_show_startup_error" in src
    assert "bascule en mode headless" not in src
    called: list[object] = []
    monkeypatch.setattr(launcher, "_has_display", lambda: True)
    monkeypatch.setattr(launcher, "_run_gui", lambda data_dir, args: (_ for _ in ()).throw(RuntimeError("tk boom")))
    monkeypatch.setattr(launcher, "_show_startup_error", lambda data_dir, exc: called.append(exc))
    monkeypatch.setattr(launcher, "_run_headless", lambda data_dir, args: (_ for _ in ()).throw(AssertionError("headless ne doit pas demarrer")))
    rc = launcher.main(["--data-dir", str(tmp_path)])
    assert rc == 1
    assert len(called) == 1 and "tk boom" in str(called[0])


def test_startup_error_text_bilingual():
    fr = launcher.startup_error_text("fr", "boom", "C:/logs/launcher.log")
    en = launcher.startup_error_text("en", "boom", "C:/logs/launcher.log")
    assert "n'a pas pu demarrer" in fr and "--no-gui" in fr and "boom" in fr
    assert "could not start" in en and "--no-gui" in en and "boom" in en
    assert launcher.startup_error_text("de", "boom", "C:/logs/launcher.log") == fr  # repli francais
