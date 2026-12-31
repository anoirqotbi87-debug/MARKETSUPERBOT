"""Tests de la verification de mise a jour au lancement du widget (v1.4.0).

Couvre : comparaison de versions, recuperation de la derniere release publique
GitHub (API JSON + repli HEAD sans API), robustesse (aucune exception, silencieux
hors-ligne ou a jour), option de desactivation (--no-update-check /
MSB_NO_UPDATE_CHECK), mode diagnostic --check-update, traductions FR/EN et
invariants du widget (bandeau cliquable qui ouvre seulement le navigateur,
aucun telechargement ni installation automatique).
"""
from __future__ import annotations

import inspect
import json
import types
import urllib.error

from desktop import launcher


class _FakeResp:
    """Fausse reponse urllib (contexte) : read() renvoie le JSON, geturl() l'URL finale."""

    def __init__(self, payload=None, url: str = "", raw: bytes | None = None):
        self._raw = raw if raw is not None else (json.dumps(payload).encode("utf-8") if payload is not None else b"")
        self._url = url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._raw

    def geturl(self) -> str:
        return self._url


# --------------------------------------------------------------------------- comparaison de versions
def test_parse_version_accepts_common_shapes():
    assert launcher.parse_version("v1.4.0") == (1, 4, 0)
    assert launcher.parse_version("1.4.0") == (1, 4, 0)
    assert launcher.parse_version(" V1.4 ") == (1, 4)
    assert launcher.parse_version("1.4.0-beta.2") == (1, 4, 0)
    assert launcher.parse_version("1.4.0+build7") == (1, 4, 0)
    assert launcher.parse_version("10.20.30") == (10, 20, 30)


def test_parse_version_rejects_garbage():
    assert launcher.parse_version("release") is None
    assert launcher.parse_version("") is None
    assert launcher.parse_version("v") is None
    assert launcher.parse_version(None) is None
    assert launcher.parse_version(1.4) is None
    assert launcher.parse_version("1..2") is None
    assert launcher.parse_version("a.b.c") is None


def test_is_newer_version_numeric_comparison():
    assert launcher.is_newer_version("1.5.0", "1.4.0") is True
    assert launcher.is_newer_version("1.4.1", "1.4.0") is True
    assert launcher.is_newer_version("1.4.0", "1.4.0") is False
    assert launcher.is_newer_version("1.3.9", "1.4.0") is False
    # comparaison numerique (pas lexicale) : 1.10 > 1.9
    assert launcher.is_newer_version("1.10.0", "1.9.9") is True
    assert launcher.is_newer_version("1.4", "1.4.0") is False
    assert launcher.is_newer_version("2.0", "1.9.9") is True
    # entrees invalides : jamais de mise a jour proposee
    assert launcher.is_newer_version("n/a", "1.4.0") is False
    assert launcher.is_newer_version("2.0.0", None) is False
    assert launcher.is_newer_version(None, "1.4.0") is False


# --------------------------------------------------------------------------- recuperation de la release
def test_fetch_latest_release_uses_github_api_and_installer_asset(monkeypatch):
    payload = {
        "tag_name": "v1.9.0",
        "html_url": "https://github.com/anoirqotbi87-debug/marketsuperbot-site/releases/tag/v1.9.0",
        "assets": [
            {"name": "SHA256SUMS.txt", "browser_download_url": "https://example.test/SHA256SUMS.txt"},
            {"name": "marketsuperbot-setup.exe", "browser_download_url": "https://example.test/MarketSuperBot-Setup.exe"},
            {"name": "MarketSuperBot-Portable.zip", "browser_download_url": "https://example.test/MarketSuperBot-Portable.zip"},
        ],
    }
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append((request.full_url, request.get_method(), request.get_header("User-agent")))
        return _FakeResp(payload)

    monkeypatch.setattr(launcher.urllib.request, "urlopen", fake_urlopen)
    info = launcher._fetch_latest_release()
    assert info == {
        "version": "1.9.0",
        "tag": "v1.9.0",
        "download_url": "https://example.test/MarketSuperBot-Setup.exe",
        "release_url": "https://github.com/anoirqotbi87-debug/marketsuperbot-site/releases/tag/v1.9.0",
    }
    assert len(calls) == 1
    assert calls[0][0] == launcher.UPDATE_API_URL
    assert calls[0][1] == "GET"
    assert calls[0][2] == f"MarketSuperBot/{launcher.APP_VERSION}"


def test_fetch_latest_release_without_installer_asset_builds_download_url(monkeypatch):
    payload = {"tag_name": "v2.0.0", "html_url": "https://github.com/x/y/releases/tag/v2.0.0", "assets": []}
    monkeypatch.setattr(launcher.urllib.request, "urlopen", lambda request, timeout=None: _FakeResp(payload))
    info = launcher._fetch_latest_release()
    assert info["version"] == "2.0.0"
    assert info["download_url"] == launcher._update_download_url()
    assert info["download_url"].endswith("/releases/latest/download/MarketSuperBot-Setup.exe")


def test_fetch_latest_release_falls_back_to_head_redirect_when_api_rate_limited(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append((request.full_url, request.get_method()))
        if request.get_method() == "GET":
            raise urllib.error.HTTPError(request.full_url, 403, "rate limit exceeded", {}, None)
        return _FakeResp(
            url="https://github.com/anoirqotbi87-debug/marketsuperbot-site/releases/tag/v2.1.3"
        )

    monkeypatch.setattr(launcher.urllib.request, "urlopen", fake_urlopen)
    info = launcher._fetch_latest_release()
    assert info is not None
    assert info["version"] == "2.1.3"
    assert info["tag"] == "v2.1.3"
    assert info["download_url"] == launcher._update_download_url()
    assert "v2.1.3" in info["release_url"]
    assert calls == [(launcher.UPDATE_API_URL, "GET"), (launcher.UPDATE_RELEASES_PAGE, "HEAD")]


def test_fetch_latest_release_offline_is_silent(monkeypatch):
    def offline(request, timeout=None):
        raise urllib.error.URLError("network unreachable")

    monkeypatch.setattr(launcher.urllib.request, "urlopen", offline)
    assert launcher._fetch_latest_release() is None


def test_fetch_latest_release_all_sources_failing_returns_none(monkeypatch):
    def always_404(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 404, "not found", {}, None)

    monkeypatch.setattr(launcher.urllib.request, "urlopen", always_404)
    assert launcher._fetch_latest_release() is None


def test_fetch_latest_release_malformed_json_returns_none(monkeypatch):
    def bad(request, timeout=None):
        if request.get_method() == "GET":
            return _FakeResp(raw=b"<html>not json</html>")
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(launcher.urllib.request, "urlopen", bad)
    assert launcher._fetch_latest_release() is None


def test_fetch_latest_release_head_without_tag_is_none(monkeypatch):
    def fake(request, timeout=None):
        if request.get_method() == "GET":
            raise urllib.error.HTTPError(request.full_url, 403, "forbidden", {}, None)
        return _FakeResp(url="https://github.com/anoirqotbi87-debug/marketsuperbot-site/releases")

    monkeypatch.setattr(launcher.urllib.request, "urlopen", fake)
    assert launcher._fetch_latest_release() is None


# --------------------------------------------------------------------------- check_for_update
def test_check_for_update_returns_info_when_newer(monkeypatch):
    latest = {
        "version": "1.5.0",
        "tag": "v1.5.0",
        "download_url": "https://example.test/MarketSuperBot-Setup.exe",
        "release_url": "https://example.test/release",
    }
    monkeypatch.setattr(launcher, "_fetch_latest_release", lambda timeout=3.0: latest)
    info = launcher.check_for_update("1.4.0")
    assert info == latest


def test_check_for_update_none_when_up_to_date_or_older(monkeypatch):
    monkeypatch.setattr(
        launcher, "_fetch_latest_release", lambda timeout=3.0: {"version": "1.4.0", "tag": "v1.4.0"}
    )
    assert launcher.check_for_update("1.4.0") is None
    monkeypatch.setattr(
        launcher, "_fetch_latest_release", lambda timeout=3.0: {"version": "1.3.0", "tag": "v1.3.0"}
    )
    assert launcher.check_for_update("1.4.0") is None


def test_check_for_update_never_raises(monkeypatch):
    def boom(timeout=3.0):
        raise RuntimeError("boom")

    monkeypatch.setattr(launcher, "_fetch_latest_release", boom)
    assert launcher.check_for_update("1.4.0") is None
    monkeypatch.setattr(launcher, "_fetch_latest_release", lambda timeout=3.0: None)
    assert launcher.check_for_update("1.4.0") is None
    monkeypatch.setattr(launcher, "_fetch_latest_release", lambda timeout=3.0: "pas un dict")
    assert launcher.check_for_update("1.4.0") is None
    monkeypatch.setattr(launcher, "_fetch_latest_release", lambda timeout=3.0: {"version": "n/a"})
    assert launcher.check_for_update("1.4.0") is None


def test_check_for_update_default_compares_against_app_version(monkeypatch):
    seen = {}

    def fake(timeout=3.0):
        seen["timeout"] = timeout
        return {"version": "99.0.0", "tag": "v99.0.0"}

    monkeypatch.setattr(launcher, "_fetch_latest_release", fake)
    info = launcher.check_for_update()
    assert info["version"] == "99.0.0"
    assert seen["timeout"] == launcher.UPDATE_CHECK_TIMEOUT_S
    # champs absents : valeurs par defaut construites
    assert info["download_url"] == launcher._update_download_url()
    assert info["release_url"] == launcher.UPDATE_RELEASES_PAGE


# --------------------------------------------------------------------------- desactivation
def test_update_check_disabled_flag_and_env(monkeypatch):
    monkeypatch.delenv(launcher.UPDATE_DISABLE_ENV, raising=False)
    assert launcher.update_check_disabled(None) is False
    assert launcher.update_check_disabled(types.SimpleNamespace(no_update_check=False)) is False
    assert launcher.update_check_disabled(types.SimpleNamespace(no_update_check=True)) is True
    for value in ("1", "true", "TRUE", "yes", "on", " On "):
        monkeypatch.setenv(launcher.UPDATE_DISABLE_ENV, value)
        assert launcher.update_check_disabled(None) is True, value
    for value in ("0", "false", "no", "off", ""):
        monkeypatch.setenv(launcher.UPDATE_DISABLE_ENV, value)
        assert launcher.update_check_disabled(None) is False, value


# --------------------------------------------------------------------------- CLI
def test_parser_accepts_update_flags():
    parser = launcher.build_parser()
    args = parser.parse_args(["--no-update-check"])
    assert args.no_update_check is True and args.check_update is False
    args = parser.parse_args(["--check-update"])
    assert args.check_update is True and args.no_update_check is False
    args = parser.parse_args([])
    assert args.check_update is False and args.no_update_check is False


def test_main_check_update_prints_json_and_exits(tmp_path, monkeypatch, capsys):
    fake_info = {
        "version": "9.9.9",
        "tag": "v9.9.9",
        "download_url": "https://example.test/MarketSuperBot-Setup.exe",
        "release_url": "https://example.test/release",
    }
    monkeypatch.setattr(launcher, "check_for_update", lambda *a, **k: fake_info)
    rc = launcher.main(["--check-update", "--data-dir", str(tmp_path / "data")])
    assert rc == 0
    out = capsys.readouterr().out
    payload = json.loads(out.strip().splitlines()[-1])
    assert payload == {"current": launcher.APP_VERSION, "update": fake_info}


# --------------------------------------------------------------------------- traductions
def test_update_translations_exist_in_both_languages():
    for lang in ("fr", "en"):
        table = launcher.TRANSLATIONS[lang]
        for key in ("update_available", "update_tip", "update_title"):
            assert table.get(key), (lang, key)
        assert "{version}" in table["update_available"], lang
        assert "{version}" in table["update_title"], lang
    assert "Télécharger" in launcher.TRANSLATIONS["fr"]["update_available"]
    assert "Download" in launcher.TRANSLATIONS["en"]["update_available"]
    assert "1.9.0" in launcher.TRANSLATIONS["fr"]["update_available"].format(version="1.9.0")
    assert "1.9.0" in launcher.TRANSLATIONS["en"]["update_title"].format(version="1.9.0")


def test_download_icon_is_defined():
    spec = launcher._ICONS["download"]
    assert spec.get("strokes")


# --------------------------------------------------------------------------- invariants widget
def test_gui_shows_update_banner_and_checks_on_startup():
    src = inspect.getsource(launcher._run_gui)
    assert "start_update_check(force=True)" in src
    assert src.count("draw_update_banner(") == 3  # definition + vues running et idle
    assert src.count("pending_update()") >= 3
    assert "state[\"update\"] = info" in src
    assert "\"download\"" in src  # icone du bandeau
    # pas de nouvel appel bloquant : la verification tourne dans un thread daemon
    assert "threading.Thread(" in src
    assert "daemon=True" in src


def test_update_banner_only_opens_browser_never_downloads_or_installs():
    src = inspect.getsource(launcher._run_gui)
    start = src.index("def open_update(")
    end = src.index("def draw_update_banner(")
    body = src[start:end]
    assert "webbrowser.open(" in body
    for forbidden in ("urlretrieve", "urlopen", "subprocess", "os.startfile", "Popen", ".write("):
        assert forbidden not in body, forbidden
    # le module n'embarque aucun telechargement automatique
    module_src = inspect.getsource(launcher)
    assert "urlretrieve" not in module_src


def test_update_banner_replaces_footer_note_only_when_update_pending():
    src = inspect.getsource(launcher._run_gui)
    # la note de bas de page et le bandeau sont exclusifs (if/else) dans les deux vues
    assert src.count("if update_info is not None:") >= 2
