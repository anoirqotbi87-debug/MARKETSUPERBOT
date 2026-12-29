@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem ============================================================
rem  MARKETSUPERBOT - MODE DEMO SIMULE (aucun MT5, aucun ordre reel)
rem  - force les flags simulation ci-dessous, puis demarre 127.0.0.1:8000
rem  - ouvre Chrome automatiquement des que le dashboard repond
rem  - aucune cle API demandee : jeton de session locale via /api/local-session
rem  MSB_NO_BROWSER=1 : desactive l'ouverture automatique de Chrome.
rem ============================================================

set "HOST=127.0.0.1"
set "PORT=8000"
set "URL=http://%HOST%:%PORT%/"
set "HEALTH=http://%HOST%:%PORT%/health"

echo ==========================================
echo  MARKETSUPERBOT - MODE DEMO SIMULE
echo  Aucun MT5, aucun ordre reel
echo ==========================================

if exist ".venv\Scripts\python.exe" (
    set "PYTHON=.venv\Scripts\python.exe"
) else (
    set "PYTHON=python"
)

"%PYTHON%" -c "import fastapi, uvicorn" >nul 2>&1
if errorlevel 1 (
    echo Erreur : Python ou les dependances sont indisponibles.
    echo Installez l'environnement avec :
    echo   py -3.12 -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -e ".[dev]"
    pause
    exit /b 1
)

rem --- Un serveur deja actif sur le port 8000 utiliserait le vrai .env : on refuse ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri '%HEALTH%' -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } } catch { }; exit 1"
if errorlevel 1 goto start_server

echo Un serveur repond deja sur le port %PORT%.
echo Fermez-le avant de lancer la Simulation pour eviter toute confusion avec le mode reel.
pause
exit /b 1

:start_server
set "USE_FAKE_BROKER=true"
set "DRY_RUN=true"
set "USE_PAPER_BROKER=false"
set "ALLOW_LIVE_TRADING=false"
set "ALLOW_REAL_CENT_TRADING=false"
rem --- Isolation : la simulation n ecrit ni les ancres de risque ni le journal du bot reel ---
set "RISK_STATE_PATH=runtime/risk_anchors_demo.json"
set "LOG_FILE=logs/demo_bot.log"

echo Demarrage du serveur simule sur %URL% ...
echo Chrome s'ouvrira automatiquement des que le dashboard repondra.
start "" /b powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0scripts\wait_and_open_dashboard.ps1" -Url "%URL%"

"%PYTHON%" -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
if errorlevel 1 echo Erreur : le serveur s'est arrete avec une erreur.
pause
exit /b 0
