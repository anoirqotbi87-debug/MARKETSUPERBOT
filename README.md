# MARKETSUPERBOT

Bot de trading algorithmique temps reel MetaTrader 5 (Exness, comptes Cent et Standard/Demo) : moteur non bloquant (`asyncio.to_thread` autour de `MetaTrader5`), ML sans lookahead, RiskManager obligatoire, agents autonomes (watchdog, risk guard, retention logs, doc sync), API FastAPI + WebSocket et dashboard sombre de monitoring/configuration.

## Demarrage rapide (Windows)
```powershell
Copy-Item .env.example .env   # remplir les identifiants MT5, jamais commits
pip install -e ".[dev]"
$env:USE_FAKE_BROKER="true"   # demo simulee sans terminal
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
```
Dashboard : http://127.0.0.1:8000/ — Securite par defaut : `DRY_RUN=true`, live et Real Cent desactives.

Pour le reel : terminal MT5 ouvert et connecte a un compte Demo d'abord — voir `docs/EXNESS_MT5_SETUP.md` et `docs/RUNBOOK_PROD.md`. Etat et architecture : `docs/AGENT_STATE.md`, `docs/ARCHITECTURE.md`.

## Tests
```powershell
$env:USE_FAKE_BROKER="true"; python -m pytest -q
python scripts/test_real_mt5.py            # dry-run garde
```
