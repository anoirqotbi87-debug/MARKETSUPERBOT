@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo  MARKETSUPERBOT - MODE DEMO SIMULE (aucun MT5, aucun ordre reel)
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
    echo   py -3.11 -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -e ".[dev]"
    pause
    exit /b 1
)

set USE_FAKE_BROKER=true
set DRY_RUN=true
set USE_PAPER_BROKER=false
set ALLOW_LIVE_TRADING=false
set ALLOW_REAL_CENT_TRADING=false

"%PYTHON%" -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
if errorlevel 1 echo Erreur : le serveur s'est arrete avec une erreur.
pause
