"""Genere les images d'arriere-plan du lanceur MarketSuperBot (theme du dashboard).

Sortie : ``desktop/assets/launcher_bg.png`` (740 x 540) — degrade sombre + halos
bleu/vert discret + grille fine + logo en filigrane (faible opacite). L'interface du
lanceur (Tk Canvas) dessine ses elements animes (bougies, ligne, particules) par-dessus.

Usage : python scripts/make_launcher_assets.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "desktop" / "assets"
W, H = 740, 540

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

    glow(110.0, 20.0, 430.0, ACCENT_BLUE, 0.30)
    glow(690.0, 520.0, 400.0, ACCENT_GREEN, 0.22)
    glow(620.0, 80.0, 260.0, ACCENT_BLUE, 0.10)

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
    size = 420
    logo = logo.resize((size, size), Image.LANCZOS)
    r, g, b, a = logo.split()
    a = a.point(lambda v: int(v * LOGO_OPACITY))
    faded = Image.merge("RGBA", (r, g, b, a))
    # Leger flou pour un rendu "lueur" en arriere-plan.
    return faded.filter(ImageFilter.GaussianBlur(0.6))


def build_background(out_path: Path | None = None) -> Path:
    out = out_path or (ASSETS / "launcher_bg.png")
    base = Image.fromarray(_build_base(), "RGB").convert("RGBA")
    mark = _logo_watermark()
    base.alpha_composite(mark, (W - 420 + 70, H - 420 + 60))
    rgb = base.convert("RGB")
    rgb.save(out, format="PNG", optimize=True)
    return out


def main() -> int:
    out = build_background()
    print(f"OK {out} ({out.stat().st_size} bytes, {W}x{H})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
