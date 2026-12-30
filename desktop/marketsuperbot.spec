# -*- mode: python ; coding: utf-8 -*-
"""Spec PyInstaller de MarketSuperBot (application Windows « one-folder »).

Construit dist/MarketSuperBot/MarketSuperBot.exe avec :
- le lanceur desktop/launcher.py comme point d'entree ;
- tout le package src/ (backend FastAPI + bot) ;
- le dashboard compile frontend/dist embarque sous frontend_dist/ (via MSB_FRONTEND_DIR).

Usage (depuis la racine du depot, frontend/dist deja compile) :
    pyinstaller desktop/marketsuperbot.spec --noconfirm --clean
"""
import importlib.util
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = []
frontend_dist = ROOT / "frontend" / "dist"
if (frontend_dist / "index.html").is_file():
    datas.append((str(frontend_dist), "frontend_dist"))
else:
    raise SystemExit(
        "frontend/dist/index.html introuvable : executez 'npm ci && npm run build' dans frontend/ avant PyInstaller."
    )

# Logo de l'application (icone de fenetre Tk + icone .exe) : desktop/assets/logo.ico, logo-256.png...
assets_dir = ROOT / "desktop" / "assets"
if (assets_dir / "logo.ico").is_file():
    datas.append((str(assets_dir), "assets"))
else:
    raise SystemExit("desktop/assets/logo.ico introuvable : logo de l'application manquant.")

hiddenimports = list(collect_submodules("src"))
hiddenimports += [
    # uvicorn charge ces modules dynamiquement (chaine d'import par nom)
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "h11",
    "websockets",
    "websockets.legacy",
    "websockets.legacy.server",
]

# Dependances ML optionnelles : embarquees si presentes dans l'environnement de build.
for optional in ("sklearn", "lightgbm"):
    if importlib.util.find_spec(optional):
        hiddenimports += collect_submodules(optional)
        datas += collect_data_files(optional)

a = Analysis(
    [str(ROOT / "desktop" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "_pytest",
        "IPython",
        "notebook",
        "matplotlib",
        "scipy.tests",
        "pandas.tests",
        "numpy.tests",
        "sklearn.tests",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MarketSuperBot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "desktop" / "assets" / "logo.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MarketSuperBot",
)
