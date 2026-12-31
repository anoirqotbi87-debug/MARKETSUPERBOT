"""Genere les images d'arriere-plan du lanceur MarketSuperBot (theme du dashboard).

Sortie : ``desktop/assets/launcher_bg.png`` (420 x 720, widget vertical sans cadre, coins arrondis
transparents — rayon 18 px — et fine bordure ``line_strong``) — degrade sombre + halos
bleu/vert discret + grille fine + logo en filigrane (faible opacite). L'interface du
lanceur (Tk Canvas) dessine ses elements animes par-dessus.

Usage : python scripts/make_launcher_assets.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "desktop" / "assets"
W, H = 420, 720
RADIUS = 18           # coins arrondis (alignes sur WIN_RADIUS de desktop/launcher.py)
BORDER_COLOR = (38, 50, 67)   # THEME["line_strong"]
BORDER_OPACITY = 0.9

# Memes couleurs que le dashboard (frontend/src/index.css).
BG_TOP = (10, 13, 18)
BG_BOTTOM = (6, 9, 13)
ACCENT_BLUE = (59, 130, 246)
ACCENT_GREEN = (16, 185, 129)
LOGO_OPACITY = 0.085


def _build_base() -> np.ndarray:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    top = np.array(BG_TOP, dtype=np.float32)
    bottom = np.array(BG_BOTTOM, dtype=np.float32)
    t = (yy / (H - 1))[..., None]
    img = top * (1.0 - t) + bottom * t

    def glow(cx: float, cy: float, radius: float, color: tuple[int, int, int], strength: float) -> None:
        nonlocal img
        d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / radius
        a = np.clip(1.0 - d, 0.0, 1.0) ** 2.1 * strength
        img = img + a[..., None] * np.array(color, dtype=np.float32) * 0.55

    glow(372.0, 0.0, 360.0, ACCENT_BLUE, 0.22)
    glow(-10.0, 740.0, 320.0, ACCENT_GREEN, 0.18)
    glow(360.0, 120.0, 240.0, ACCENT_BLUE, 0.08)

    # Grille fine (6 px d'ecart) facon terminal de trading.
    for x in range(0, W, 46):
        img[:, x, :] += 5.5
    for y in range(0, H, 46):
        img[y, :, :] += 5.5

    # Vignette douce.
    nx = (xx - W / 2) / (W / 2)
    ny = (yy - H / 2) / (H / 2)
    vig = 1.0 - 0.30 * np.clip(nx * nx + ny * ny, 0.0, 1.0)
    img = img * vig[..., None]
    return np.clip(img, 0, 255).astype(np.uint8)


def _logo_watermark() -> Image.Image:
    logo = Image.open(ASSETS / "logo.png").convert("RGBA")
    size = 260
    logo = logo.resize((size, size), Image.LANCZOS)
    r, g, b, a = logo.split()
    a = a.point(lambda v: int(v * LOGO_OPACITY))
    faded = Image.merge("RGBA", (r, g, b, a))
    # Leger flou pour un rendu "lueur" en arriere-plan.
    return faded.filter(ImageFilter.GaussianBlur(0.6))


def _rounded_masks() -> tuple[np.ndarray, np.ndarray]:
    """Masques anti-alleges (suréchantillonnage x4) : (interieur arrondi, liseré de bordure)."""
    ss = 4
    big = Image.new("L", (W * ss, H * ss), 0)
    draw = ImageDraw.Draw(big)
    draw.rounded_rectangle((0, 0, W * ss - 1, H * ss - 1), radius=RADIUS * ss, fill=255)
    outer = np.asarray(big.resize((W, H), Image.LANCZOS), dtype=np.float32) / 255.0

    inner_big = Image.new("L", (W * ss, H * ss), 0)
    ImageDraw.Draw(inner_big).rounded_rectangle(
        (ss, ss, W * ss - 1 - ss, H * ss - 1 - ss), radius=max(1, RADIUS - 1) * ss, fill=255
    )
    inner = np.asarray(inner_big.resize((W, H), Image.LANCZOS), dtype=np.float32) / 255.0
    ring = np.clip(outer - inner, 0.0, 1.0)
    return outer, ring


def build_background(out_path: Path | None = None) -> Path:
    out = out_path or (ASSETS / "launcher_bg.png")
    base = Image.fromarray(_build_base(), "RGB").convert("RGBA")
    mark = _logo_watermark()
    mark_size = 260
    mx = (W - mark_size) // 2
    my = int(H * 0.46) - mark_size // 2
    base.alpha_composite(mark, (mx, my))
    arr = np.asarray(base, dtype=np.float32).copy()

    outer, ring = _rounded_masks()
    # Fine bordure interieure (line_strong) sur le liseré exterieur.
    for c in range(3):
        arr[..., c] = arr[..., c] * (1.0 - ring * BORDER_OPACITY) + BORDER_COLOR[c] * ring * BORDER_OPACITY
    arr[..., 3] = np.clip(outer * 255.0, 0, 255)
    # Hors du masque : pixels totalement transparents (nettoyage RGB).
    arr[outer <= 0.001, :3] = 0.0
    out_img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
    out_img.save(out, format="PNG", optimize=True)
    return out


def main() -> int:
    out = build_background()
    print(f"OK {out} ({out.stat().st_size} bytes, {W}x{H})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
