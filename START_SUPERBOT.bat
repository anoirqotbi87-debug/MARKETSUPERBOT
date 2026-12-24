@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo  MARKETSUPERBOT - LANCEMENT (config lue depuis .env)
echo ==========================================
echo  Securite : aucun flag live force par ce script.
echo  Verifiez .env : DRY_RUN, ALLOW_LIVE_TRADING, ALLOW_REAL_CENT_TRADING.
echo  Pre-requis reel : terminal MT5 ouvert et connecte (session reutilisee si login vide).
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

if not exist ".env" echo Attention : .env absent ; les valeurs par defaut sont utilisees.

"%PYTHON%" -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
if errorlevel 1 echo Erreur : le serveur s'est arrete avec une erreur.
pause
