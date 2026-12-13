@echo off
cd /d "%~dp0"
echo ==========================================
echo  MARKETSUPERBOT - LANCEMENT (config lue depuis .env)
echo ==========================================
echo  Securite : aucun flag live force par ce script.
echo  Verifiez .env : DRY_RUN, ALLOW_LIVE_TRADING, ALLOW_REAL_CENT_TRADING.
echo  Pre-requis reel : terminal MT5 ouvert et connecte (session reutilisee si login vide).
echo ==========================================
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
pause
