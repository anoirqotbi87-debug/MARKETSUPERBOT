"""Tests de la refonte UI du lanceur Windows (v1.2.0, 2026-12-30).

Couvre : theme du dashboard, helpers de dessin (couleurs, coins arrondis, bougies),
asset de fond (logo en filigrane), resolution des assets en source, coherence de
version launcher / installeur / workflow, et invariants statiques de la nouvelle UI.
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest

from desktop import launcher

DESKTOP = Path(launcher.__file__).resolve().parent
REPO = DESKTOP.parent


# --------------------------------------------------------------------------- version
def test_version_1_2_0_is_consistent_everywhere():
    assert launcher.APP_VERSION == "1.2.0"
    iss = (DESKTOP / "installer.iss").read_text(encoding="utf-8")
    assert '#define MyAppVersion "1.2.0"' in iss
    wf = (DESKTOP / "release-windows.workflow.yml").read_text(encoding="utf-8")
    assert 'default: "1.2.0"' in wf
    assert '$version = "1.2.0"' in wf


# --------------------------------------------------------------------------- theme dashboard
def test_theme_matches_dashboard_tokens():
    css = (REPO / "frontend" / "src" / "index.css").read_text(encoding="utf-8")
    tokens = dict(re.findall(r"--(\w+):\s*(#[0-9A-Fa-f]{6})", css))
    # memes jetons que :root du dashboard
    for key in ("bg", "card", "txt", "mut", "ok", "bad", "warn", "acc"):
        assert launcher.THEME[key].upper() == tokens[key].upper(), key
    # jetons supplementaires du lanceur coherents avec la palette sombre
    assert launcher.THEME["panel"] == "#0D1219"
    assert launcher.THEME["line"] == "#1A2230"
    assert launcher.THEME["line_strong"] == "#263243"
    assert launcher.THEME["dim"] == "#5B6676"


# --------------------------------------------------------------------------- helpers de dessin
def test_color_helpers():
    assert launcher.hex_to_rgb("#090C10") == (9, 12, 16)
    assert launcher.hex_to_rgb("fff") == (255, 255, 255)
    assert launcher.rgb_to_hex((9.4, 12.6, 300)) == "#090DFF"
    assert launcher.blend_color("#000000", "#FFFFFF", 0.0) == "#000000"
    assert launcher.blend_color("#000000", "#FFFFFF", 1.0) == "#FFFFFF"
    assert launcher.blend_color("#000000", "#FFFFFF", 0.5) == "#808080"
    # bornes t hors [0, 1]
    assert launcher.blend_color("#102030", "#405060", -3) == "#102030"
    assert launcher.blend_color("#102030", "#405060", 7) == "#405060"


def test_rounded_rect_points_geometry():
    pts = launcher.rounded_rect_points(10, 20, 110, 60, 12, steps=4)
    assert len(pts) % 2 == 0
    assert len(pts) >= 4 * 2
    xs, ys = pts[0::2], pts[1::2]
    # tous les points restent dans la boite englobante
    assert min(xs) == pytest.approx(10, abs=0.01)
    assert max(xs) == pytest.approx(110, abs=0.01)
    assert min(ys) == pytest.approx(20, abs=0.01)
    assert max(ys) == pytest.approx(60, abs=0.01)
    # premier point : debut du coin haut-gauche (cercle centre en (10+r, 20+r), angle 180)
    assert pts[0] == pytest.approx(10, abs=0.01)
    assert pts[1] == pytest.approx(32, abs=0.01)
    # rayon superieur a la demi-hauteur : borne automatiquement (pas de point hors boite)
    clamp = launcher.rounded_rect_points(0, 0, 200, 10, 50, steps=2)
    assert min(clamp[1::2]) >= -0.01 and max(clamp[1::2]) <= 10.01
    # rayon nul : simple rectangle (4 sommets)
    assert launcher.rounded_rect_points(0, 0, 10, 10, 0) == [0, 0, 10, 0, 10, 10, 0, 10]
    # coordonnees inversees tolerees
    assert launcher.rounded_rect_points(10, 10, 0, 0, 0) == [0, 0, 10, 0, 10, 10, 0, 10]


def test_button_style_has_all_keys_and_overrides():
    style = launcher._button_style()
    required = {
        "fill", "hover", "press", "outline", "outline_hover", "text", "text_hover",
        "title", "title_hover", "hint", "hint_hover", "accent", "accent_hover",
        "icon_bg", "icon_line", "chevron", "chevron_hover",
    }
    assert required <= set(style)
    assert style["fill"] == launcher.THEME["card"]
    assert style["hover"] == "#1A2230"
    assert style["outline"] == launcher.THEME["line"]
    custom = launcher._button_style(fill="#123456")
    assert custom["fill"] == "#123456"
    assert custom["outline"] == launcher.THEME["line"]  # le reste est conserve


def test_gen_candles_is_deterministic_and_normalized():
    candles = launcher._gen_candles(seed=7, count=72)
    assert len(candles) == 72
    for o, h, l, c in candles:
        assert 0.0 <= l <= 1.0 and 0.0 <= h <= 1.0
        assert 0.0 <= o <= 1.0 and 0.0 <= c <= 1.0
        assert h >= max(o, c) - 1e-9
        assert l <= min(o, c) + 1e-9
    lows = [l for _, _, l, _ in candles]
    highs = [h for _, h, _, _ in candles]
    assert min(lows) == pytest.approx(0.0, abs=1e-9)
    assert max(highs) == pytest.approx(1.0, abs=1e-9)
    assert launcher._gen_candles(seed=7, count=72) == candles
    assert launcher._gen_candles(seed=8, count=72) != candles
    # bornes : petite serie
    assert len(launcher._gen_candles(seed=1, count=2)) == 2


def test_launcher_constants():
    assert (launcher.LAUNCHER_W, launcher.LAUNCHER_H) == (740, 540)
    assert launcher.ANIM_MS == 50
    assert launcher._LauncherFx.STEP_PX > 0
    assert 0 < launcher._LauncherFx.SPEED < launcher._LauncherFx.STEP_PX


# --------------------------------------------------------------------------- assets
def test_assets_dir_resolves_in_source():
    assets = launcher.assets_dir()
    assert assets == DESKTOP / "assets"
    assert (assets / "logo.ico").is_file()
    assert (assets / "logo-64.png").is_file()
    assert (assets / "launcher_bg.png").is_file()


def test_launcher_background_asset_is_valid_dark_watermark():
    PIL = pytest.importorskip("PIL.Image")
    bg_path = DESKTOP / "assets" / "launcher_bg.png"
    img = PIL.open(bg_path).convert("RGB")
    assert img.size == (launcher.LAUNCHER_W, launcher.LAUNCHER_H)
    # image sombre (theme dashboard) : luminance moyenne basse
    raw = img.resize((74, 54)).tobytes()
    triples = [raw[i : i + 3] for i in range(0, len(raw), 3)]
    lum = sum(0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in triples) / len(triples)
    assert lum < 40.0
    # fichier leger (embarque dans le bundle)
    assert bg_path.stat().st_size < 400_000


def test_make_launcher_assets_script_keeps_logo_low_opacity():
    script = (REPO / "scripts" / "make_launcher_assets.py").read_text(encoding="utf-8")
    assert "LOGO_OPACITY = 0.085" in script
    assert "(740, 540)" in script or "W, H = 740, 540" in script
    assert "launcher_bg.png" in script


# --------------------------------------------------------------------------- traductions v1.2.0
def test_new_ui_keys_exist_in_both_languages():
    fr = launcher.TRANSLATIONS["fr"]
    en = launcher.TRANSLATIONS["en"]
    for key in (
        "card_sim_title",
        "card_real_title",
        "chip_recommended",
        "chip_live",
        "no_autostart_note",
        "footer_local",
    ):
        assert key in fr and key in en, key
    assert fr["card_sim_title"] == "Démarrer en simulation"
    assert en["chip_recommended"] == "RECOMMENDED"
    assert "127.0.0.1" in fr["footer_local"] and "127.0.0.1" in en["footer_local"]


# --------------------------------------------------------------------------- invariants UI
def test_gui_uses_canvas_theme_fx_and_background():
    src = inspect.getsource(launcher._run_gui)
    assert "tk.Canvas" in src
    assert "launcher_bg.png" in src
    assert "_LauncherFx(" in src
    assert "_CanvasButton(" in src
    assert "ANIM_MS" in src
    # plus de Frame/Button Tk classiques : toute la surface est dessinee sur le canvas
    assert "tk.Frame" not in src
    assert "tk.Button" not in src
    # toujours aucun demarrage automatique
    assert '"mode": None' in src
    assert src.count("start_mode(") == 3


def test_check_reports_background_asset(tmp_path, monkeypatch):
    import json

    out = tmp_path / "check.json"
    monkeypatch.delenv("MSB_FRONTEND_DIR", raising=False)
    launcher.main(["--check", "--lang", "fr", "--data-dir", str(tmp_path / "data"), "--check-json", str(out)])
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["version"] == "1.2.0"
    assert payload["assets_ok"] is True
    assert payload["background_ok"] is True
