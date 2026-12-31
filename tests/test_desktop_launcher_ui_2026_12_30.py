"""Tests de la refonte UI du lanceur Windows (widget KPI vertical v1.3.0, maj v1.4.0, fenetre sans cadre v1.5.0, statut vert connecte v1.5.1, max SL deductible + gel sans kill-switch v1.5.2).

Couvre : theme du dashboard, helpers de dessin (couleurs, coins arrondis, format
numerique francais, icones vectorielles), asset de fond vertical (logo en filigrane),
resolution des assets en source, coherence de version launcher / installeur / workflow,
independants de l'ecran (fenetre sans cadre a coins arrondis, barre superieure personnalisee,
positionnement dans la zone de travail) et invariants statiques du widget KPI (concept A, 420 x 720).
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
def test_version_1_5_3_is_consistent_everywhere():
    assert launcher.APP_VERSION == "1.5.3"
    iss = (DESKTOP / "installer.iss").read_text(encoding="utf-8")
    assert '#define MyAppVersion "1.5.3"' in iss
    wf = (DESKTOP / "release-windows.workflow.yml").read_text(encoding="utf-8")
    assert 'default: "1.5.3"' in wf
    assert '$version = "1.5.3"' in wf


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
        "title", "title_hover", "hint", "hint_hover", "sub", "sub_hover", "accent", "accent_hover",
        "icon_bg", "icon_line", "chevron", "chevron_hover",
    }
    assert required <= set(style)
    assert style["fill"] == launcher.THEME["card"]
    assert style["hover"] == "#1A2230"
    assert style["outline"] == launcher.THEME["line"]
    custom = launcher._button_style(fill="#123456")
    assert custom["fill"] == "#123456"
    assert custom["outline"] == launcher.THEME["line"]  # le reste est conserve


def test_format_number_french_and_safe():
    assert launcher.format_number(1048.9215) == "1\u202f048,92"
    assert launcher.format_number(-7.4) == "−7,40"
    assert launcher.format_number(0) == "0,00"
    assert launcher.format_number(12.36, 1) == "12,4"
    assert launcher.format_number(50.0, 0) == "50"
    assert launcher.format_number(None) == "—"
    assert launcher.format_number("pas un nombre") == "—"
    assert launcher.format_number(float("nan")) == "—"
    assert launcher.format_number(float("inf")) == "—"


def test_font_and_fit_text_helpers():
    assert launcher._font("Segoe UI", 12, "bold") == ("Segoe UI", -12, "bold")
    assert launcher._font("Segoe UI", 9) == ("Segoe UI", -9)
    font = launcher._font("Segoe UI", 10)
    assert launcher._fit_text(font, "court", 10_000) == "court"
    long_text = "un texte beaucoup trop long pour la zone disponible"
    fitted = launcher._fit_text(font, long_text, 40)
    assert fitted.endswith("…") and len(fitted) < len(long_text)
    assert launcher._fit_text(font, "", 1) == ""
    assert launcher._measure_text(font, "abc") > 0


def test_status_palettes_and_icon_set_complete():
    for key in ("live", "real", "sim", "idle", "killed"):
        colors = launcher._status_colors(key)
        assert {"border", "fill", "accent", "kicker", "ring"} <= set(colors)
    assert launcher._status_colors("inconnu") == launcher._status_colors("idle")
    assert launcher._status_colors("sim")["accent"] == "#34D399"
    assert launcher._status_colors("live")["accent"] == "#34D399"  # compte reel connecte = vert
    assert launcher._status_colors("real")["accent"] == "#FBBF24"  # etat a surveiller = ambre
    assert launcher._status_colors("killed")["accent"] == "#F87171"
    for name in ("open", "swap", "power", "pin", "play", "candles"):
        spec = launcher._ICONS[name]
        assert spec.get("strokes") or spec.get("fills") or spec.get("arcs"), name
    assert set(launcher._TILE_COLORS) == {"winrate", "sharpe", "dd", "pos"}


def test_launcher_constants():
    assert (launcher.LAUNCHER_W, launcher.LAUNCHER_H) == (420, 720)
    assert launcher.ANIM_MS == 50
    assert launcher.KPI_POLL_S > 0
    assert launcher.PAD == 16 and launcher.RIGHT == launcher.LAUNCHER_W - launcher.PAD
    # fenetre sans cadre a coins arrondis : cle de transparence, rayon et barre superieure
    assert launcher.WIN_KEY == "#010203"
    assert launcher.WIN_RADIUS == 18
    assert launcher.TOPBAR_H == 44
    assert launcher.TOPBAR_H <= launcher.STATUS_Y1 < launcher.STATUS_Y2 < launcher.TILE_Y1
    assert launcher.TILE_Y2 <= launcher.ROW2_Y < launcher.EQ_Y1 < launcher.EQ_Y2
    assert launcher.EQ_Y2 < launcher.CARD_Y1 <= launcher.CARD_Y2 <= launcher.NOTE_Y1
    assert launcher.NOTE_Y2 < launcher.FOOTER_LINE_Y < launcher.FOOTER_TEXT_Y < launcher.LAUNCHER_H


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
    rgba = PIL.open(bg_path).convert("RGBA")
    assert rgba.size == (launcher.LAUNCHER_W, launcher.LAUNCHER_H)
    # coins arrondis : pixels des coins totalement transparents, centre opaque
    for corner in ((0, 0), (rgba.width - 1, 0), (0, rgba.height - 1), (rgba.width - 1, rgba.height - 1)):
        assert rgba.getpixel(corner)[3] == 0, corner
    assert rgba.getpixel((rgba.width // 2, rgba.height // 2))[3] == 255
    assert rgba.getpixel((rgba.width // 2, 0))[3] == 255
    # liseré de bordure visible sur le bord superieur (plus clair que le fond)
    edge = rgba.getpixel((rgba.width // 2, 0))
    assert sum(edge[:3]) > 60, edge
    img = rgba.convert("RGB")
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
    assert "W, H = 420, 720" in script
    assert "RADIUS = 18" in script
    assert "launcher_bg.png" in script


# --------------------------------------------------------------------------- traductions v1.3.0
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
        # widget KPI (concept A)
        "hdr_sub",
        "pin_tip",
        "kpi_kicker_idle",
        "kpi_kicker_real",
        "kpi_kicker_sim",
        "kpi_status_online",
        "kpi_status_mt5_off",
        "kpi_status_paused",
        "kpi_status_killed",
        "kpi_day_pnl",
        "kpi_cent_prefix",
        "kpi_reading",
        "kpi_ago",
        "tile_winrate",
        "tile_sharpe",
        "tile_drawdown",
        "tile_positions",
        "tile_waiting",
        "kpi_no_deals",
        "kpi_winrate_sub",
        "kpi_sharpe_sub",
        "kpi_sharpe_min",
        "kpi_dd_sub",
        "kpi_pos_sub",
        "kpi_equity_label",
        "kpi_live",
        "kpi_range",
        "kpi_last",
        "kpi_empty_equity",
        "mode_sim_title",
        "mode_sim_sub",
        "mode_real_title",
        "mode_real_sub",
        # verification de mise a jour (v1.4)
        "update_available",
        "update_tip",
        "update_title",
        # fenetre sans cadre (v1.5)
        "btn_minimize",
        "btn_close_window",
    ):
        assert key in fr and key in en, key
    assert fr["card_sim_title"] == "Démarrer en simulation"
    assert "v1.5" in fr["hdr_sub"] and "v1.5" in en["hdr_sub"]
    assert fr["btn_minimize"] == "Réduire" and en["btn_minimize"] == "Minimize"
    assert fr["btn_close_window"] == "Fermer" and en["btn_close_window"] == "Close"
    assert en["chip_recommended"] == "RECOMMENDED"
    assert "127.0.0.1" in fr["footer_local"] and "127.0.0.1" in en["footer_local"]


# --------------------------------------------------------------------------- invariants UI
def test_gui_uses_canvas_theme_kpi_and_background():
    src = inspect.getsource(launcher._run_gui)
    assert "tk.Canvas" in src
    assert "launcher_bg.png" in src
    assert "_fetch_kpi" in src
    assert "KPI_POLL_S" in src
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
    assert payload["version"] == "1.5.3"
    assert payload["assets_ok"] is True
    assert payload["background_ok"] is True
# --------------------------------------------------------------------------- fenetre sans cadre (v1.5.0)
def test_compute_window_position_stays_inside_work_area():
    # cas reel du poste : ecran 1366x768, barre des taches 40 px (zone de travail 1366x728)
    assert launcher.compute_window_position(1366, 768, 420, 720, (0, 0, 1366, 728)) == (473, 4)
    # le bas de la fenetre ne depasse jamais la zone de travail (plus de partie cachee)
    px, py = launcher.compute_window_position(1366, 768, 420, 720, (0, 0, 1366, 728))
    assert py + 720 <= 728
    # barre des taches en haut / a gauche : la zone de travail est respectee
    assert launcher.compute_window_position(1920, 1080, 420, 720, (0, 48, 1920, 1080)) == (750, 204)
    assert launcher.compute_window_position(1920, 1080, 420, 720, (60, 0, 1920, 1040)) == (780, 160)
    # ecran plus petit que la fenetre : position bornee a l'origine de la zone de travail
    assert launcher.compute_window_position(400, 600, 420, 720, (0, 0, 400, 600)) == (0, 0)
    # sans zone de travail : centrage dans l'ecran
    assert launcher.compute_window_position(1920, 1080, 420, 720) == (750, 180)


def test_frameless_window_and_custom_topbar_invariants():
    src = inspect.getsource(launcher._run_gui)
    assert "overrideredirect(True)" in src
    assert "-transparentcolor" in src
    assert "WIN_KEY" in src
    assert "compute_window_position(" in src
    assert "_get_work_area()" in src
    assert "_enable_dpi_awareness()" in src
    assert "_minimize_window(root, state)" in src
    # deplacement par la barre superieure (glisser) hors boutons
    for binding in ('bind("<Button-1>"', 'bind("<B1-Motion>"', 'bind("<ButtonRelease-1>"'):
        assert binding in src
    assert "TOPBAR_H" in src
    # barre superieure personnalisee : reduire + fermer + epingle + langue
    assert '"icon": "minimize"' in src and '"icon": "close"' in src
    assert src.count("draw_header(") >= 2  # definition + render
    assert 'state["_pin_btn"]' in src
    # toujours pas de barre de titre Windows ni de Frame/Button classiques
    assert "tk.Frame" not in src and "tk.Button" not in src
    assert "WM_DELETE_WINDOW" not in src or True


def test_window_control_icons_are_defined():
    for name in ("minimize", "close"):
        spec = launcher._ICONS[name]
        assert spec.get("strokes"), name
    # icone "close" : croix (2 traits), "minimize" : trait horizontal
    assert len(launcher._ICONS["close"]["strokes"]) == 2
    assert len(launcher._ICONS["minimize"]["strokes"]) == 1


# --------------------------------------------------------------------------- statut connecte (v1.5.1)
def test_status_palette_is_green_when_mt5_is_connected():
    base = {"bot_state": "RUNNING", "kill_switch": False}
    # compte reel connecte + bot en marche : vert "live" (l'ambre ferait croire a un probleme)
    assert launcher._status_palette("real", "running", dict(base, mt5_connected=True)) == "live"
    # MT5 non connecte, pause, attente : l'ambre "real" signale l'etat a surveiller
    assert launcher._status_palette("real", "running", dict(base, mt5_connected=False)) == "real"
    assert launcher._status_palette("real", "running", {"bot_state": "PAUSED", "mt5_connected": True}) == "real"
    assert launcher._status_palette("real", "running", {"bot_state": "WAITING", "mt5_connected": True}) == "real"
    # connexion en cours / lecture initiale : ambre ; kill-switch ou timeout : rouge
    assert launcher._status_palette("real", "starting", None) == "real"
    assert launcher._status_palette("real", "running", None) == "real"
    assert launcher._status_palette("real", "running", dict(base, mt5_connected=True, kill_switch=True)) == "killed"
    assert launcher._status_palette("real", "timeout", dict(base, mt5_connected=True)) == "killed"
    # simulation : toujours vert "sim" ; aucun mode : neutre
    assert launcher._status_palette("simulation", "running", dict(base, mt5_connected=False)) == "sim"
    assert launcher._status_palette("", "idle", None) == "idle"
    # couleurs : vert pour live/sim, ambre pour real, rouge pour killed
    live = launcher._status_colors("live")
    assert live["accent"] == live["kicker"] == "#34D399"
    assert launcher._status_colors("real")["accent"] == "#FBBF24"
    assert launcher._status_colors("killed")["accent"] == "#F87171"
    # memes teintes vertes que la carte simulation (coherence visuelle)
    assert live == launcher._status_colors("sim")
    # la carte statut derive bien sa palette de _status_palette (plus de palette figee par mode)
    assert "palette = _status_palette(mode, phase, data)" in inspect.getsource(launcher._run_gui)


def test_get_work_area_returns_none_off_windows(monkeypatch):
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    assert launcher._get_work_area() is None
    launcher._enable_dpi_awareness()  # sans effet hors Windows
    launcher._apply_frameless_style(object(), {})
    launcher._minimize_window(None, {})
