# AGENTS.md — MARKETSUPERBOT

Point d'entrée pour tout agent IA / vibe coding travaillant sur ce dépôt. **Lire ce fichier en premier**, puis `docs/AGENT_STATE.md` (journal détaillé de toutes les sessions) avant toute intervention.

## 1. Règles d'or — le bot live est fragile

Une instance live tourne sur ce PC via l'application installée (`%LOCALAPPDATA%\Programs\MarketSuperBot`, données `%LOCALAPPDATA%\MarketSuperBot`, API `127.0.0.1:8000`, compte MT5 **DEMO** Exness). Par défaut, l'agent est **strictement en lecture seule** :

- **Ne jamais** modifier le `.env` live ni le `.env` du dépôt, redémarrer / arrêter / installer l'application, fermer ou ouvrir une position, toucher MT5, le kill-switch ou les ancres (`runtime/risk_anchors.json`).
- **Aucun** POST/PUT/PATCH/DELETE vers l'API live (le reset des compteurs / kill-switch est un acte du propriétaire via le dashboard ou `POST /api/reset-risk`).
- **Ne jamais afficher un jeton** : `API_ACCESS_TOKEN` se lit dans le `.env` live et s'utilise seulement en en-tête `Authorization: Bearer <token>` (avec `X-MSB-Client: dashboard` pour `/api/local-session`). `/health` est public, le reste ne l'est pas.
- Ne jamais committer `.env`, `runtime/`, `logs/`, `dist/`, `build/`, `release/`, `*.log`, secrets.
- Pendant l'essai en cours (voir §3) : **aucun changement de seuil, de risque ou de profil** sans demande explicite du propriétaire ; pas d'empilement d'idées.
- Git : identité non configurée globalement, ne pas modifier `git config`. Committer avec
  `git -c user.name="anoirqotbi87-debug" -c user.email="anoirqotbi87@gmail.com" commit ...`
  Remote privé : `https://github.com/anoirqotbi87-debug/MARKETSUPERBOT.git` (dépôt privé ; les releases publiques sont sur `anoirqotbi87-debug/marketsuperbot-site`).

## 2. Workflow permanent demandé par le propriétaire (01/01/2027)

À chaque modification (doc ou code) :

1. Si du code a changé : lancer les tests ciblés puis la suite complète (§6).
2. Committer, `git push origin main`, `git pull --ff-only`, vérifier `git rev-list --left-right --count origin/main...HEAD` = `0 0` et `git status` propre.
3. Vérifier la chaîne de livraison : GitHub Release `latest` (dépôt privé et vitrine publique `marketsuperbot-site`, 3 assets Setup/Portable.zip/SHA256SUMS.txt), GitHub Pages `https://anoirqotbi87-debug.github.io/marketsuperbot-site/`, Vercel production `https://marketsuperbot-site.vercel.app/` (déploiement par CLI locale déjà authentifiée ; sources du site dans `site/`). Redéployer seulement si le site a changé.
4. Si nouvelle version : bump complet (§6 « Version »), rebuild EXE, packaging, smoke test, copie Bureau `MarketSuperBot_v<version>\`, releases, vitrine, puis mise à jour de l'app par le propriétaire (jamais par l'agent).
5. Ajouter une **section datée** à `docs/AGENT_STATE.md` (décision, fichiers, commits, tests, état live, limites).
6. Pendant l'essai : ajouter le relevé dans `C:\Users\Anoir\Desktop\MarketSuperBot\SUIVI_PERF_TRIAL_2027-01-15.md` (hors dépôt, volontaire).

## 3. État actuel (au 01/01/2027 18:40)

- **Version livrée et installée : v1.5.7** (exe 24 842 794 o ; correctif cooldown serveur v1.5.7). Release `latest` = v1.5.7, Pages et Vercel = v1.5.7. Dernier commit `main` : `3698f2b`.
- **Essai conservateur en cours** : profil actif depuis le **01/01/2027 01:16** (J0 réel) → checkpoint **J7 = 08/01/2027**, rapport final **J15 = 15/01/2027**. Plan : `docs/PLAN_ACTION_SURVEILLANCE_2026-12-31.md`. Suivi quotidien : `C:\Users\Anoir\Desktop\MarketSuperBot\SUIVI_PERF_TRIAL_2027-01-15.md`.
- **Profil d'essai (`.env` généré par `desktop/launcher.py::build_env_text`)** : `SIGNAL_ADX_MIN=20`, `MAX_POSITIONS_PER_SYMBOL=1`, `MAX_SPREAD_POINTS_CRYPTO=650` (valeur retenue par le propriétaire), `SIGNAL_H1_TREND_FILTER=true`, `SIGNAL_ATR_SL_MULT=2.5`, `SIGNAL_ATR_TP_MULT=3.0`, session 0–24, `ML_THRESHOLD=0.62`, garde-fous `RISK_BOT_MAX_DAILY_LOSS_PCT=10`, `RISK_BOT_MAX_DRAWDOWN_PCT=20`, `RISK_BOT_MAX_CONSECUTIVE_LOSSES=4`, `LOSS_COOLDOWN_MINUTES=15`, spreads FX 20 / métaux 300.
- **Dernier relevé (01/01 18:29, lecture seule)** : `RUNNING`, kill-switch off, équité 178,88 USD, `bot_pnl_today` −1,26 USD, DD bot 3,08 %, SL consécutifs **2/4**, 7 positions héritées du 31/12, 0 position BTC ouverte ; verdict **vigilance**. 3 entrées BTCUSD sous l'essai à 640 pts, 2 SL −2,39 USD (≈ 07:33 et ≈ 18:15 heure locale).
- **Comptage de l'essai** : `n` = positions ouvertes **après le 01/01/2027 01:16** ; les 7 positions ouvertes le 31/12 sous l'ancien profil = **héritées** (hors `n`, mais dans le P&L du compte).
- **Garde-fous** : perte jour bot 10 %, DD bot 20 %, 4 SL consécutifs (gel des entrées sans kill-switch), kill-switch catastrophique compte. Alertes immédiates du plan (§3.3) : kill-switch, bot arrêté > 4 h hors veille, MT5 déconnecté > 15 min, perte jour > 8 %, DD > 15 %, 2 SL même symbole dans la même heure, écart de config.

## 4. Carte des fichiers

| Fichier | Rôle |
|---|---|
| `docs/AGENT_STATE.md` | **Journal de bord chronologique** de toutes les sessions (décisions, commits, tests, builds, états live). À lire en dernier tiers pour l'actualité ; **y ajouter une section datée à chaque session**. |
| `docs/PLAN_ACTION_SURVEILLANCE_2026-12-31.md` | Plan de l'essai en cours : profil, baselines, relevés, critères Go/No-Go, calendrier, règles de sécurité. |
| `README.md` | Démarrage, sécurité par défaut, garde-fous, tests, packaging Windows. |
| `docs/ARCHITECTURE.md`, `docs/DASHBOARD_CONTRACT.md`, `docs/RUNBOOK_PROD.md`, `docs/EXNESS_MT5_SETUP.md`, `docs/GUIDE_UTILISATEUR.md` | Architecture, contrat API/dashboard, exploitation, setup MT5, guide utilisateur. |
| `C:\Users\Anoir\Desktop\MarketSuperBot\` | Livrables de suivi **hors dépôt** : `SUIVI_PERF_TRIAL_2027-01-15.md`, `PLAN_ACTION_SURVEILLANCE_2026-12-31.md` (copie), `RAPPORT_PERF_2026-12-31.md`, backtests. |
| `desktop/` | `launcher.py` (lanceur Tk + `build_env_text`), `installer.iss`, `marketsuperbot.spec`, `release-windows.workflow.yml` (miroir de `.github/workflows/release-windows.yml`), `assets/`. |
| `site/` | Vitrine web (dépôt public séparé `marketsuperbot-site`, déployée sur GitHub Pages et Vercel). |
| `src/` | `core/config.py` (Settings pydantic), `brokers/mt5_exness/`, `strategy/signals.py`, `risk/manager.py`, `main.py` (orchestrateur), `api/`, `agents/`. |
| `frontend/` | Dashboard React/Vite + TypeScript (`npm run build`, `lint`, `i18n:check`). |
| `scripts/` | `hourly_perf_snapshot.py` (snapshot lecture seule), `replay_paper.py`, `test_real_mt5.py`, `train_model.py`, etc. |

## 5. Carte du code (repères)

- **Config** : `src/core/config.py` (`Settings`, variables `.env`), `.env.example` documenté. Le `.env` de la **racine du dépôt n'est pas lu** par l'app installée : le lanceur régénère `%LOCALAPPDATA%\MarketSuperBot\.env` à chaque démarrage depuis `desktop/launcher.py::build_env_text` (seul `API_ACCESS_TOKEN` est conservé).
- **Orchestrateur** : `src/main.py` — boucle 5 s, décisions par symbole (`decision ... status=... reason=...` dans `logs/bot.log`, une ligne INFO par symbole et par bougie), cooldown après perte par symbole (`loss_cooldown`), exécution seulement si `running` / non pause / non kill.
- **Signal** : `src/strategy/signals.py` (ML + tendance EMA/H1, RSI, ADX, spread/session, filtres de coût, SL/TP ATR).
- **Risque** : `src/risk/manager.py` (`RiskManager.evaluate_order` obligatoire, sizing, lot minimum plafonné), `RiskGuardAgent` (`src/agents/agents.py`).
- **API** : `src/api/app.py` (FastAPI + WebSocket, dashboard sur `/`), `src/core/scanner.py` (registre des décisions et rejets).
- **Desktop** : `desktop/launcher.py` (`APP_VERSION`, `build_env_text`, UI Tk bilingue), `desktop/marketsuperbot.spec`, `desktop/installer.iss` (`MyAppVersion`).

## 6. Tests, build, version

```powershell
# Tests backend (jamais contre le live)
$env:USE_FAKE_BROKER="true"
.\.venv\Scripts\python.exe -m pytest -q                      # dernier état connu : 545 passed, 1 warning (~85 s)
.\.venv\Scripts\python.exe -m pytest -q tests\test_loss_cooldown_tick_fige_20270101.py   # exemple cible

# Frontend
cd frontend; npm run lint; npm run build; npm run i18n:check

# EXE (jamais le port 8000 du live ; smoke test sur port dédié et data-dir temporaire)
.\.venv\Scripts\python.exe -m PyInstaller desktop\marketsuperbot.spec --noconfirm --clean
.\dist\MarketSuperBot\MarketSuperBot.exe --check --data-dir "$env:TEMP\msb-check"
.\dist\MarketSuperBot\MarketSuperBot.exe --no-gui --no-browser --mode simulation --data-dir "$env:TEMP\msb-smoke" --port 8765
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" desktop\installer.iss    # -> release\MarketSuperBot-Setup.exe (ignoré par git)
```

**Version (chaîne à bumper ensemble)** : `desktop/launcher.py` (`APP_VERSION`), `desktop/installer.iss` (`MyAppVersion`), `desktop/release-windows.workflow.yml` + `.github/workflows/release-windows.yml` (miroir), `site/index.html`, `site/GUIDE_INSTALLATION_FR-EN.md`, et le test de cohérence `test_version_1_5_7_is_consistent_everywhere` dans `tests/test_desktop_launcher_ui_2026_12_30.py` (renommer/ajuster à chaque bump). Livraison : copie Bureau `MarketSuperBot_v<version>\`, releases GitHub privée + publique, Pages/Vercel.

## 7. Tâches ouvertes / reprises

- **Essai en cours (priorité)** : relever l'état à 08:30 chaque jour dans `SUIVI_PERF_TRIAL_2027-01-15.md` (lecture seule) ; checkpoint **J7 le 08/01/2027** (continuer / rollback selon le plan §5) ; **rapport complet J15 le 15/01/2027** (`RAPPORT_PERF_2027-01-15.md` sur le Bureau, via MT5 `history_deals_get` en lecture seule).
- **À surveiller** : SL consécutifs 2/4 (4 = gel des entrées sans kill-switch ; un trade gagnant du bot décrémente), DD bot 3,08 % (seuils d'alerte 15 % / rollback, garde-fou 20 %), perte jour 0,70 % (alerte 8 %, garde-fou 10 %), comportement BTCUSD après le SL de 18:15 (cooldown 15 min borné en v1.5.7).
- **Résolu** : le workflow GitHub de release est poussé (`.github/workflows/release-windows.yml`, commits `5d718c4` / `ccdb58c`) ; garder le miroir `desktop/release-windows.workflow.yml` aligné. Vercel : déploiement par CLI locale depuis le projet vitrine (pas de lien automatique dépôt→Vercel à ce jour).
- **Scalper** : étapes 1 (débloquer : sizing lot minimum plafonné, ADX, session 0–24, spreads par classe) et 2 (filtre de coût relatif `SIGNAL_MAX_SPREAD_ATR_PCT=0` neutre + journal de décisions) livrées le 30/12/2026 ; aucune étape suivante lancée. Le plan d'origine `ANALYSE_0_TRADE_ET_PLAN_SCALPER_2026-12-30.md` n'est pas versionné dans `docs/` — ne rien empiler avant le rapport J15.
- **Reset compteurs / kill-switch** : acte du propriétaire uniquement (dashboard « Réinitialiser les compteurs » ou `POST /api/reset-risk`).

## 8. Pièges connus

- `logs/bot.log` est en **heure locale Paris** (UTC+1) ; les deals MT5 sont en UTC → toujours préciser le fuseau dans les relevés.
- Le shell par défaut (Git Bash) réinitialise le `cwd` entre appels ; `find` récursif sur le dépôt est lent ; `gh` n'est pas installé (API GitHub via `curl` avec le jeton déjà en cache, jamais affiché) ; la CLI Vercel locale est authentifiée mais `npx vercel` est lent.
- Ne pas lancer l'installateur ni le binaire sur le dossier de données live ; ne pas utiliser le port 8000 pour un smoke test.
- Tests longs sur ce poste avec Python 3.14 (imports numpy lents) : utiliser le `.venv` du dépôt.
