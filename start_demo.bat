@echo off
cd /d "%~dp0"
echo ==========================================
echo  MARKETSUPERBOT - MODE DEMO SIMULE (aucun MT5, aucun ordre reel)
echo ==========================================
set USE_FAKE_BROKER=true
set DRY_RUN=true
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
pause
