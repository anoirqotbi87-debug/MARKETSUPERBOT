@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem ============================================================
rem  MARKETSUPERBOT - Lanceur REEL CENT (config lue depuis .env)
rem  - demarre le serveur local 127.0.0.1:8000 s'il n'est pas deja actif
rem  - ouvre Chrome automatiquement des que le dashboard repond
rem  - aucune cle API demandee : jeton de session locale via /api/local-session
rem  Securite : aucun flag live n'est force ici. Verifiez .env :
rem  DRY_RUN, ALLOW_LIVE_TRADING, ALLOW_REAL_CENT_TRADING.
rem  Pre-requis reel : terminal MT5 ouvert et connecte.
rem  MSB_NO_BROWSER=1 : desactive l'ouverture automatique de Chrome.
rem ============================================================

set "HOST=127.0.0.1"
set "PORT=8000"
set "URL=http://%HOST%:%PORT%/"
set "HEALTH=http://%HOST%:%PORT%/health"

echo ==========================================
echo  MARKETSUPERBOT - LANCEMENT REEL CENT
echo  Config lue depuis .env - aucun flag live force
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

if not exist ".env" echo Attention : .env absent ; les valeurs par defaut sont utilisees.

rem --- Serveur deja actif ? on ouvre simplement le dashboard, sans double lancement ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri '%HEALTH%' -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } } catch { }; exit 1"
if errorlevel 1 goto start_server

echo Serveur deja actif sur le port %PORT% : ouverture du dashboard...
call :open_dashboard
exit /b 0

:start_server
echo Demarrage du serveur sur %URL% ...
echo Chrome s'ouvrira automatiquement des que le dashboard repondra.
start "" /b powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0scripts\wait_and_open_dashboard.ps1" -Url "%URL%"

"%PYTHON%" -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
if errorlevel 1 echo Erreur : le serveur s'est arrete avec une erreur.
pause
exit /b 0

:open_dashboard
if "%MSB_NO_BROWSER%"=="1" (
    echo MSB_NO_BROWSER=1 : ouverture de Chrome ignoree.
    exit /b 0
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\wait_and_open_dashboard.ps1" -Url "%URL%" -TimeoutSec 5
exit /b 0
