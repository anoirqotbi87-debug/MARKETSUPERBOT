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
1. `python scripts/test_real_mt5.py` (dry), puis `--live --confirm EXECUTE_DEMO`.
2. Ameliorer le ML : le modele actuel (`runtime/model.pkl`, accuracy ~50% sur donnees brutes) donne proba ~0.50 < seuil 0.62, donc **aucun trade** tant qu'il n'a pas d'avantage predictif. Features/regimes a enrichir avant tout live reel.
3. Verifier `order_calc_margin` reel (bridge le calcule via order_check/margin ; FakeBroker approxime).
4. Recreer `.env` depuis `.env.example` si login programmatique voulu (absent le 2026-12-12, voir journal).
5. Alerting externe optionnel, backtest dedie (hors scope chantier).
6. Committer les modifications non commitees (dashboard live, `START_SUPERBOT.bat`, scripts de test/entrainement) — en attente de demande explicite.

## Journal de suivi logs / bugs (demande utilisateur 2026-12-12 : tracer ameliorations et bugs durablement)
| ID | Symptome (log) | Cause racine | Correction | Statut |
|---|---|---|---|---|
| BUG-001 | `MT5 initialize failed: (-10005, IPC timeout)` au demarrage live (`bridge.py._connect_sync`) | Terminal MT5 non pret / IPC lent au 1er lancement | Retry 3 tentatives backoff 2/4/6s + message explicite ; fallback gracieux `FakeBroker` dans `main.py` (plus de crash orchestrateur) | Corrige, verifie connexion reelle demo 2026-12-12 |
| BUG-002 | **Ecran noir dashboard** en mode live | Cumule : (a) `frontend/dist` obsoleted non rebuild apres fix `main.tsx` (`import {App}` nomme vs default undefined -> crash React), (b) selecteur Zustand objet neuf a chaque render dans `App.tsx`, (c) `startup_provider` remplacait le provider sans re-souscrire `_on_telemetry_event` -> zero broadcast WS apres `init`, (d) `RealTelemetryProvider.get_candles()` retournait `[]` et `_candle_loop` attendait 60s pour 1 bougie, (e) doublons de timestamps -> `lightweight-charts setData` leve une erreur | Rebuild `npm run build` (nouveau bundle), selecteur primitif, re-souscription a chaque creation de provider (mock ET reel), cache bougies MT5 reel (200/symbole, bulk WS `candles` a la connexion + refresh 15s avec retry), bulk `signals`/`logs`/`equity_curve` a la connexion WS, dedupe triee des bougies cote store frontend | Corrige et verifie 2026-12-12 : demo (mock) et live MT5 OK, WS init+candles+logs recus, `/api/state` bougies=200/symbole |
| BUG-003 | `health.mt5_connected` toujours `false` en live | `AppState.snapshot()` n'expose jamais de cle `connected` | `mt5_connected = bool(snap.connected or snap.account)` dans `RealTelemetryProvider.get_system_health` | Corrige, `mt5_connected=true` verifie en live |
| BUG-004 | `rates EURUSD: Symbol unavailable ... (-5, incompatible versions)` au demarrage live | Course : boucle bougies du provider avant la fin de `mt5.initialize` concurrente | Retry unique apres 2s dans `_candle_loop` ; l'erreur transitoire ne bloque plus les bougies | Corrige, bougies reelles M5 recues au 1er tour utile. Reproduit le 2026-12-13 au lancement via `START_SUPERBOT.bat` (1re sonde `/health` externe en timeout pendant l'init, puis reponses normales 0,45s, bougies 200/symbole) — comportement transitoire confirme, aucune action requise |
| BUG-005 | **Ecran noir dashboard persistant** (toutes relances, demo comme live) | `CommandBar.tsx` : `format(new Date(), 'HH:mm:ss UTC')` (date-fns v2) leve `RangeError: Format string contains an unescaped latin alphabet character 'U'` des le 1er rendu (initialiseur `useState`) et chaque seconde (intervalle). Sans ErrorBoundary, React 18 demonte tout l'arbre -> page noire (fond body `#0b0f14`). Reproduit en Node avec la version installee, puis preuve CDP headless (navigate/timeouts, DOM vide) avant correctif | Echappement du litteral : `"HH:mm:ss 'UTC'"` (x2). Rebuild frontend, verification CDP : DOM rendu complet (KPIs, chart, positions), zero exception JS | Corrige et verifie 2026-12-13 : rendu prouve via CDP (`root_children=1`, innerText KPIs/compte/prix), bundle `index-BEbmtYGY.js` |
| AUDIT-001 | Ecrans de metriques faux/incomplets en mode reel | (a) Free Margin standard = `margin_free_raw/100` code en dur (affiche `$5,00` pour 500 USD sur compte Standard), (b) `equity_curve` toujours vide cote RealTelemetryProvider, (c) 404 `/favicon.ico` a chaque chargement, (d) aucun `logs/bot.log` en mode uvicorn (logging fichier seulement dans `amain()`) | (a) division par `account.cent_scale`, (b) deque d'equite alimentee dans `_position_loop`, (c) `<link rel="icon" href="data:,">`, (d) FileHandler `logs/bot.log` ajoute dans le lifespan API | Corrige et verifie 2026-12-13 : Free Margin `$500,00`, equity_curve=230 points puis topic WS, zero 404 console, `logs/bot.log` cree (INFO provider + connexion MT5) ; tests 11/11 |
| DEV-001 | `test_ws.py` plante en fin de session : `'list' object has no attribute 'get'` | Script de test dev suppose un payload dict ; le topic `positions` envoie une liste | Hors produit ; corriger le script si reutilise | Dette dev |
| DETTE-001 | 17 warnings `datetime.utcnow()` deprecies (Python 3.14) + erreurs ruff preexistantes dans `src/` hors fichiers touches le 2026-12-12 | Code historique | `routes.py`/`config.py` ruff-clean apres correctifs ; reste le nettoyage global | Dette |

## Ameliorations Globales 2026-12-13 (Mission Unique)
### 1. Exness Real Cent, Calcul de Lots & Securite des Ordres
- **CentConverter** : detection auto comptes Cent (USC/devise centime/suffixe `c`/cent_scale=100), exposition systematique valeur brute + equivalente standard (USD) dans logs, API, UI
- **RiskManager** : dimensionnement lots depuis risque autorise (`risk_per_trade_pct`) et perte par lot sur distance SL (`tick_value`, `tick_size`, `point`), normalisation `volume_step`, bornes `volume_min`/`volume_max`/`max_strategy_lots`/`real_cent_max_lot`, verification marge (`order_calc_margin`), spread max, plafonds journaliers/drawdown/exposition, kill-switch prioritaire
- **Verrou compte reel** : bloque execution sur `ACCOUNT_TRADE_MODE_REAL` sauf si `ALLOW_LIVE_TRADING=true` (+ `ALLOW_REAL_CENT_TRADING=true` pour Cent reel)
- **Symboles Exness** : support suffixe `c` auto (`EURUSDc`, `XAUUSDc`, `BTCUSDc`) + autres formats, `mt5.symbol_select`, lecture dynamique props (`volume_min`, `volume_max`, `volume_step`, `point`, `digits`, `stops_level`, `spread`, `trade_tick_value`, `trade_tick_size`)

### 2. Modification Interactive SL/TP depuis Graphique + Rollback
- **Endpoint** : `POST /api/positions/{ticket}/levels` avec `request_id`, `symbol`, `sl`, `tp`, `source` (`CHART_DRAG`, `CHART_INPUT`, `POSITION_DRAWER`), `client_timestamp`, `expected_version`, estimation impact (`estimated_loss_raw/standard`, `estimated_profit_raw/standard`)
- **Validation & Execution** : `TRADE_ACTION_SLTP` valide BUY (`sl < bid`, `tp > ask`) et SELL (`sl > ask`, `tp < bid`), arrondi `digits`, controle `stops_level * point` + spread, verification impact risque via `RiskManager`
- **Rejet codes** : `STOPS_LEVEL_VIOLATION`/10016, `RISK_LIMIT_EXCEEDED`, `INVALID_PRICE_PRECISION`, `POSITION_CLOSED_OR_STALE`, `MT5_DISCONNECTED` — renvoie `rollback_to` + emet `POSITION_LEVELS_REJECTED`
- **Evenements WS** : `position_levels_pending`, `position_levels_updated`, `position_levels_rejected` sur `WS /ws/telemetry`
- **UI Chart** : glisser-deposer SL/TP avec apercu temps reel (points, %, USC + USD) sans spam API ; au relachement passe `PENDING`, envoi requete, rollback immediat si refus/erreur avec alerte visuelle + log `RISK`/`WARN`

### 3. Ergonomie Graphique, Raccourcis Clavier & Parametrage Pro
- **Graphiques** (`lightweight-charts` + store 60 FPS `requestAnimationFrame`) : lignes `Entry`/`SL`/`TP` interactives, marqueurs ML (`BUY`/`SELL`/`EXIT`/`RISK_BLOCK`) filtrables avec infobulle (confiance ML, regime, spread, decision `RiskManager`), courbe `Equity`/`Balance`/`% Drawdown` avec seuils risque
- **Raccourcis clavier** (desactives dans champs saisie, aide `?`) : `Space` (pause/reprise), `1`/`2`/`3`/`4` (`M1`/`M5`/`M15`/`H1`), `R` (recentrer/auto-scale), `G` (bascule graphique/equite), `Alt+K` (modale `KILL_SWITCH` double confirmation), `Esc` (fermer modales/panneaux)
- **Parametrage complet a chaud & presets** : sauvegarde persistante (`config/runtime_config.json`) validation stricte mode/securite, symboles/suffixe `c`/spread, gestion risque, strategie/ML/SL/TP/trailing, mode affichage (`CENT_AND_STD`, `CENT_ONLY`, `STD_ONLY`) et profils/presets nommes

### 4. Agents Autonomes, Documentation MD & Git/GitHub
- **Agents internes** (`src/agents/`) : maintient actifs et fiables `HealthWatchdogAgent`, `RiskGuardAgent`, `LogRetentionAgent`, `DocSyncAgent`
- **Documentation auto-mise a jour** : `docs/AGENT_STATE.md` (et `docs/DASHBOARD_CONTRACT.md` si applicable) avec etat reel, decisions, tests executes, historique modifications
- **Git/GitHub Windows** : `.gitignore` propre (`.env`, secrets, caches/logs inutiles exclus), commits atomiques clairs, verification absence secrets avant synchronisation

## Etat live verifie 2026-12-13 (post-ameliorations)
- Backend FastAPI demarre OK, endpoints `/health`, `/api/state`, `/api/config`, `/ws/telemetry` operationnels
- Frontend Vite build OK (`npm run build` — 385 kB JS, 15 kB CSS)
- WebSocket protocol teste : init/account/health/positions/candle/signal/log/config/position_levels_* topics streaming
- Mock provider (`MockExnessCentStream`) simule Exness Real Cent (USC, cent_scale=100, symboles EURUSDc/XAUUSDc/BTCUSDc)
- Tests pytest : **11/11 passed**
- Dashboard accessible : http://localhost:5173 (frontend) + http://127.0.0.1:8000 (API docs)

## Historique
- 2026-12-11 Chantiers 0-7 construits, tests 11/11, dry-run MT5 exit 0, fusion API session parallele (React/Vite + mock provider), backend ML numpy par defaut (imports sklearn/lightgbm trop lents sur ce poste).
- 2026-12-12 Continuation : BUG-001 corrige (retry MT5 + fallback), entrainement ML reels sur rates MT5 demo -> `runtime/model.pkl` (~50%), dashboard reel branche (RealTelemetryProvider), puis BUG-002/003/004 corriges (ecran noir, `mt5_connected`, course initialize/bougies), rebuild frontend, verification live demo 473181701 (bougies reelles 200/symbole, aucun ordre emis), tests 11/11, journal logs/bugs cree ci-dessus.
- 2026-12-13 Mission Unique : Amelioration globale complete (Exness Cent/Risque, SL/TP interactif+rollback, Graphiques/Raccourcis/Parametres, Agents/Doc), tests 11/11, build frontend OK, documentation mise a jour.

## Audit Agent 3 — 2026-12-13 (corrections production)
- **SECURITE CRITIQUE (SEC-001)** : mot de passe MT5 reel trouve en clair dans le working tree local de `.env.example` (modification non commitee ; historique GitHub verifie propre, version committee a valeurs vides). Fichier purge (identifiants vides, defauts surs `DRY_RUN=true`/`ALLOW_LIVE=false`), `mt5_password` passe en `SecretStr` (`mt5_password_plain` pour le bridge uniquement). `START_SUPERBOT.bat` ne force plus `ALLOW_LIVE_TRADING=true`. Recommandation : rotation du mot de passe MT5 par precaution.
- **Cent/Standard corrige** : `CentConverter` ne deduit plus le mode Cent du suffixe symbole ; detection sur la devise (`USC`...). Un compte Standard USD reste echelle 1 meme avec des symboles `EURUSDc` demo. `AccountSnapshot.is_cent` derive de `cent_scale` (plus code en dur).
- **Risque durci** : `RiskGuardAgent` utilise `max_daily_loss_pct`/`max_drawdown_pct` configures (plus de seuil 2% code en dur) et synchronise `AppState.kill_switch` ; `evaluate_order` applique `REAL_CENT_MAX_TRADES` et estime le profit au TP ; `evaluate_levels_modify`/`impact_estimate` centralisent la validation SL/TP (direction, `stops_level`) reutilisee par bridge (reel : `order_check` avant `TRADE_ACTION_SLTP`, prix normalises) et FakeBroker.
- **API reelle corrigee** : `account_mode` mappe vers `DEMO|REAL_CENT|REAL_STANDARD` (valeur `REAL` invalide avant), PnL journalier/drawdown reels depuis RiskManager, `profit_standard = profit/cent_scale`, prix courant depuis les ticks, `open_time`/`magic` reels, `ping_ms`/`tick_lag_ms` mesures, Kill-Switch synchronise RiskManager<->AppState, `config/runtime_config.json` relu au demarrage (lifespan) et champs etendus appliques a chaud (lots max, marge, SL/TP points, dry_run). Alias `/api/health` ajoute. Evenements SL/TP emis en `POSITION_LEVELS_PENDING/UPDATED/REJECTED` (majuscules ; frontend accepte les deux casses).
- **MT5** : retry connexion sans basculement silencieux vers FakeBroker en mode reel (reconnexion toutes les 10 s) ; `Tick.spread_points` reel via `point` ; positions incluent `time`.
- **Frontend** : ChartPanel reecrit en price lines `createPriceLine` avec hit-test souris (±7 px), apercu d'impact au volume reel, envoi optimiste + rollback store sur `ok=false`/erreur/`POSITION_LEVELS_REJECTED` ; marqueurs ML filtrables alignes sur les bougies ; spread tick reel. Store : topics tick stockes, `pendingLevels`, raccourcis deja presents (`Space`, `1-4`, `R`, `G`, `Alt+K`, `Esc`, `?`). PositionsPanel : onglet Historique base sur les logs TRADE/RISK, PnL selon devise/echelle reelle. LogsPanel : auto-scroll corrige (nouveau en haut). Hook WS : selecteurs atomiques Zustand. ConfigPanel : synchronisation config serveur (anti-ecrasement si dirty), verrous live retires (avertissement seulement).
- **Structure** : scripts racine (`test_ws.py`, `test_cycle.py`, `train_model.py`, `run_server.py`) deplaces dans `scripts/` (bug payload liste de `test_ws` corrige) ; `docs/RUNBOOK_PROD.md` ajoute.
- **Verification 2026-12-13** : pytest **16/16 passed** (122 s, threads BLAS=1) ; `ruff check src tests scripts` **clean** ; `npm run build` OK (404 kB JS / 17 kB CSS) ; scan secrets vide ; plus aucun `datetime.utcnow()` dans `src/`.
