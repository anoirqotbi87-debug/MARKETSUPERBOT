# AGENT_STATE — MARKETSUPERBOT

## Audit Chantier 0 (2026-12-11)
- Windows 10.0.19045, Python par defaut 3.14.6 (`C:\Python314\python.exe`), aussi 3.11/3.12/3.13 disponibles via `py`.
- Git 2.56.1, repo `main...origin/main`, remote `https://github.com/anoirqotbi87-debug/MARKETSUPERBOT.git`.
- MetaTrader5 5.0.5735 installe, terminal `C:\Program Files\MetaTrader 5\terminal64.exe` present, **non lance au depart**; un `mt5.initialize()` de probe l'a lance (PID constate) mais n'a pas obtenu de session comptee dans le timeout (IPC pipe sans reponse rapide) : **aucun login/password configure**, donc aucun compte connecte prouve. Ne pas supposer un compte connecte avant verification `account_info()` apres login manuel/demo dans le terminal.
- Libs presentes (Python 3.14 defaut) : pydantic, pydantic-settings, fastapi, uvicorn, pandas, numpy, sklearn, lightgbm, xgboost, pytest, httpx, MetaTrader5.
- Repo initial : uniquement `README.md` + `.git`.

## Architecture livree (Chantiers 1-5)
Voir `docs/ARCHITECTURE.md` et `docs/EXNESS_MT5_SETUP.md`.
- `src/core/` config pydantic-settings, CentConverter (USC->USD /100), modeles, EventBus, AppState thread-safe.
- `src/brokers/mt5_exness/` ExnessMT5Bridge (tout MT5 via `asyncio.to_thread`), resolution suffixe `c`/`m`/auto + fallback liste symboles, specs dynamiques, normalisation volume/prix/SL-TP (stops_level), filling IOC/FOK derive du bitmask, order_check avant order_send, pas de retry aveugle sur le send. `FakeBroker` memoire pour tests/demo sans terminal.
- `src/data/features.py` features deterministes, que des donnees passees (rolling/shift passes, `target` = close suivant uniquement pour l'entrainement, jamais en entree).
- `src/ml/model.py` LightGBM si dispo sinon HistGradientBoosting sklearn, split walk-forward chronologique 80/20, save/load pickle, proba latest + seuil.
- `src/strategy/signals.py` ML + tendance EMA + RSI + spread/session, breakeven/trailing helpers.
- `src/risk/manager.py` RiskManager.evaluate_order obligatoire : sizing `loss_per_lot=(sl_pts*point/tick_size)*tick_value`, risque %equity (unite compte, donc centimes sur Cent) ou fixe, bornes volume_min/max/step + max_strategy_lots, marge, spread, daily loss, drawdown, exposition, kill-switch, verrous reel/Real Cent (ALLOW_LIVE_TRADING + ALLOW_REAL_CENT_TRADING + REAL_CENT_MAX_LOT).
- `src/agents/agents.py` HealthWatchdogAgent, RiskGuardAgent, LogRetentionAgent, DocSyncAgent.
- `src/api/app.py` FastAPI fusionne (session parallele detectee pendant le chantier : frontend React/Vite + `src/api/provider.py` MockExnessCentStream + `routes.py`/`schemas.py` conserves et integres tels quels) : router telemetrie (`/api/state`, `/api/config`, `/ws/telemetry`, `/health`) + endpoints orchestrateur (`/state` double affichage USC/USD, `/account`, `/positions`, `/config`, `/control/start|pause|kill`, `/trade/open|close` gardes par RiskManager, `/ws/stream`), lifespan demarre provider mock ET orchestrateur, sert `frontend/dist` si build (`/`, `/static`, `/app`) sinon page d'attente. Fallback `orjson`->`json` stdlib si orjson absent (routes.py).
- `src/main.py` orchestrateur : boucle 5s, refresh compte/positions, ticks+features+signal par symbole, execution seulement si running/non-pause/non-kill.

## Securite par defaut
- `.env.example` uniquement, `.env` gitignore, aucun secret dans le code.
- `DRY_RUN=true`, `ALLOW_LIVE_TRADING=false`, `ALLOW_REAL_CENT_TRADING=false` par defaut.
- FakeBroker uniquement si `USE_FAKE_BROKER=true` (tests) — le mode reel exige le terminal connecte.

## Tests (Chantier 7) — resultats reels 2026-12-11
- Suite pytest 11 tests : **11/11 PASSED** au total (run complet initial 8 passed / 3 failed corriges puis reverifies : `test_cent_usc`, `test_api_health_and_state`, `test_no_lookahead_shift`). Couverture : cent USC->USD, normalisation volume, stops_level, no-lookahead, ML walk-forward, strategy, risk reel bloque sans flags, sizing demo cent, FakeBroker e2e open/modify/close, API TestClient health/state/page.
- **Lenteur poste** : imports numpy/pandas/scikit-learn extremement lents sous Python 3.14 (numpy seul ~97s, suite complete ~525-622s). Backend ML par defaut = regression logistique NumPy maison (`ML_BACKEND=numpy`) ; LightGBM/scikit-learn en opt-in explicite (`ML_BACKEND=lightgbm|sklearn`, extra `.[ml]`) car leurs imports depassaient les timeouts sur ce poste. Lancer les tests avec `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`.
- Script reel : `python scripts/test_real_mt5.py` (dry-run) **verifie exit 0** le 2026-12-11 (aucun ordre). Mode `--live` exige `--confirm EXECUTE_DEMO|EXECUTE_REAL_CENT` (+ doubles flags env pour reel). **Test reel MT5 NON execute** : aucun compte prouve connecte (terminal lance par la probe initiale, sans login configure). Voir EXNESS_MT5_SETUP.
- Scan secrets : aucun `MT5_PASSWORD`/secret dans le repo (grep vide hors `.env.example` vide), `.env` absent et gitignore ; `node_modules/`, `dist/`, `config/runtime_config.json`, `logs/`, `runtime/` ignores avant commit.

## Dettes / prochaines etapes
1. Ouvrir MT5, login compte Demo Exness (ou Cent demo), verifier suffixe reel dans Market Watch, remplir `.env`.
2. `python scripts/test_real_mt5.py` (dry), puis `--live --confirm EXECUTE_DEMO`.
3. Entrainer ML sur historique reel : brancher un job d'entrainement (feature_matrix sur rates MT5) -> `runtime/model.pkl`, sinon proba=0.5 neutre (aucun trade ML).
4. Verifier `order_calc_margin` reel (bridge le calcule via order_check/margin ; FakeBroker approxime).
5. Alerting externe optionnel, backtest dedie (hors scope chantier).

## Historique
- 2026-12-11 Chantiers 0-7 construits, tests 11/11, dry-run MT5 exit 0, fusion API session parallele (React/Vite + mock provider), backend ML numpy par defaut (imports sklearn/lightgbm trop lents sur ce poste).
