# MARKETSUPERBOT

Bot de trading algorithmique temps reel MetaTrader 5 (Exness, comptes Cent et Standard/Demo) : moteur non bloquant (`asyncio.to_thread` autour de `MetaTrader5`), ML sans lookahead, RiskManager obligatoire, agents autonomes (watchdog, risk guard, retention logs, doc sync), API FastAPI + WebSocket et dashboard sombre de monitoring/configuration.

## Prerequis

- Windows 10/11 pour le trading reel MT5 (terminal MetaTrader 5 installe et connecte) ; Linux/macOS suffisent pour les tests et le mode simulation (`USE_FAKE_BROKER=true`).
- Python 3.11+ (3.12 recommande) et `pip`.
- Node.js 20+ (22 recommande) avec `npm` pour construire le dashboard (`frontend/`).

## Demarrage rapide depuis le ZIP GitHub

Le ZIP de `main` contient tout le code, les tests, les scripts et `docs/`, mais volontairement **aucun secret** : pas de `.env`, pas de `runtime/` (ancres de risque, logs, modele ML), pas de `frontend/dist` preconstruit. Apres extraction :

```powershell
cd MARKETSUPERBOT-main
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev,ml]"   # [ml] optionnel si pas d'entrainement ML
Copy-Item .env.example .env
# Generer un jeton et le copier dans API_ACCESS_TOKEN (>= 32 caracteres) dans .env :
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
# Renseigner MT5_LOGIN / MT5_PASSWORD / MT5_SERVER (ou laisser vide pour reutiliser la session MT5 ouverte)

cd frontend
npm ci
npm run build
cd ..

.\.venv\Scripts\python.exe -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
```

Dashboard : http://127.0.0.1:8000/ — Securite par defaut : `DRY_RUN=true`, live et Real Cent desactives (`ALLOW_LIVE_TRADING=false`, `ALLOW_REAL_CENT_TRADING=false`). Sans `frontend/dist` le serveur repond uniquement une page invitant a lancer `npm run build` dans `frontend/` : l'etape `npm ci && npm run build` est donc obligatoire pour l'interface. Toutes les variables reconnues sont listees et commentees dans `.env.example`.

En mode simulation sans terminal MT5 ni argent reel :

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
# ou double-clic sur start_demo.bat (force USE_FAKE_BROKER=true, DRY_RUN=true et journalise dans runtime/risk_anchors_demo.json)
```

`USE_FAKE_BROKER=true` est reserve aux tests fonctionnels de flux. Pour un replay paper reproductible sur donnees, configurer `PAPER_TICKS_CSV` avec un CSV horodate (`timestamp,symbol,mid[,spread_points]`) puis `USE_PAPER_BROKER=true` et `DRY_RUN=true`; trades et snapshots d'equite sont journalises dans `runtime/paper-trades.jsonl`. Sans fichier de ticks, la courbe fournie est synthetique et ne prouve aucune performance.

L'API demande un `API_ACCESS_TOKEN` aleatoire d'au moins 32 caracteres pour les donnees de compte et les commandes; le dashboard le garde uniquement dans `sessionStorage` jusqu'a la fermeture de l'onglet. Sur la boucle locale uniquement (serveur et client sur `127.0.0.1`/`localhost`, en-tete `Host` loopback et en-tete `X-MSB-Client: dashboard`), le dashboard recupere automatiquement ce jeton au chargement via `GET /api/local-session` : aucune cle n'est demandee. En cas d'acces distant (ou si le bootstrap echoue), la saisie manuelle du jeton reste le repli. `/health` reste public. Ne pas exposer l'API sur un reseau sans TLS.

Les lanceurs Windows `start_demo.bat` et `START_SUPERBOT.bat` utilisent automatiquement `.venv\Scripts\python.exe` s'il existe, verifient FastAPI et Uvicorn, demarrent le serveur s'il n'est pas deja actif (sinon ils reutilisent l'instance en cours), puis ouvrent Chrome automatiquement des que `/health` repond (script `scripts/wait_and_open_dashboard.ps1`, journal `logs/launcher.log`; `MSB_NO_BROWSER=1` desactive l'ouverture du navigateur). Ils conservent la console ouverte en cas d'erreur. `start_demo.bat` force la simulation, desactive le trading reel et Real Cent, et refuse de demarrer si un serveur repond deja sur le port 8000.

## Garde-fous risque (garde-fou double niveau)

- `RISK_BOT_GUARD_ENABLED=false` (defaut) : comportement historique, `MAX_DAILY_LOSS_PCT` / `MAX_DRAWDOWN_PCT` evalues sur l'equity totale du compte, rearmes au rollover UTC.
- `RISK_BOT_GUARD_ENABLED=true` : le RiskGuard surveille le bot seul (`MAGIC_NUMBER`) — perte journaliere `RISK_BOT_MAX_DAILY_LOSS_PCT`, drawdown depuis le pic intraday `RISK_BOT_MAX_DRAWDOWN_PCT`, SL consecutifs `RISK_BOT_MAX_CONSECUTIVE_LOSSES` (compteur deductible : chaque SL du bot +1, chaque trade gagnant du bot -1 plancher 0 ; le trading reste permis tant que le compteur est sous le seuil ; au seuil, les nouvelles entrees sont gelees **sans kill-switch** et la reprise est automatique des qu'un trade gagnant du bot ramene le compteur sous le seuil, ou au rollover UTC ; reinitialiser le kill-switch ou les ancres de risque remet aussi le compteur a zero) — et un garde-fou catastrophique du compte : niveau de marge < `ACCOUNT_KILL_MARGIN_LEVEL_PCT` % ou baisse d'equity totale >= `ACCOUNT_KILL_EQUITY_DROP_PCT` %. Ce dernier est **permanent** : il ne se rearme qu'avec une reinitialisation explicite (« Reinitialiser les compteurs » dans le dashboard ou `POST /api/reset-risk`). Aucun garde-fou ne ferme ni ne modifie les positions.

## Replay historique local (sans broker)

Le replay prend un CSV chronologique multi-symbole avec `timestamp,symbol,mid` (ticks) ou `timestamp,symbol,open,high,low,close` (barres), et `spread_points` optionnel. Une colonne `signal` optionnelle (`BUY`/`SELL`) ouvre une position au premier prix du tick/barre; les champs `volume`, `stop_loss_points` et `take_profit_points` peuvent remplacer les valeurs par defaut. Aucun signal ni strategie n'est invente automatiquement.

```powershell
$env:USE_FAKE_BROKER="true"; $env:USE_PAPER_BROKER="false"; $env:DRY_RUN="true"
$env:ALLOW_LIVE_TRADING="false"; $env:ALLOW_REAL_CENT_TRADING="false"
python scripts/replay_paper.py --csv data\history.csv --trades-out runtime\replay-2026-01.jsonl `
  --report-out runtime\replay-2026-01.json --source-name "Nom du jeu historique" `
  --source-url "https://URL-publique-du-jeu-de-donnees"
```

### Exemple synthétique prêt à exécuter

`data/example-paper.csv` contient quatre ticks synthétiques EURUSD et un signal `BUY`. Ce fichier ne représente pas des données de marché et ne prouve aucune performance. La colonne `spread_points` est volontairement absente pour vérifier le spread par défaut.

Depuis la racine du dépôt, sous Windows PowerShell :

```powershell
$env:DRY_RUN="true"
$env:USE_FAKE_BROKER="false"
$env:USE_PAPER_BROKER="true"
$env:ALLOW_LIVE_TRADING="false"
$env:ALLOW_REAL_CENT_TRADING="false"
python scripts/replay_paper.py --csv data\example-paper.csv --trades-out runtime\example-paper-trades.jsonl --report-out runtime\example-paper-report.json --source-name "Exemple synthetique local — aucune donnee de marche"
```

Le replay n'ouvre aucune connexion MT5 et n'envoie aucun ordre réel. Les fichiers `runtime\example-paper-trades.jsonl` et `runtime\example-paper-report.json` ne doivent pas déjà exister, car le script refuse de les écraser.

Le rapport enregistre symboles/periode, fills/rejets, P&L net, commissions, courbe d'equite, drawdown maximal, exposition brute maximale et ratio entre perte realisee et stop prevu. Spread/slippage/commission sont explicites; swaps/financement ne sont pas inclus. Les fichiers de sortie existants ne sont jamais ecrases. Pour les barres OHLC, le moteur applique un ordre intrabar fixe open-low-high-close; ce n'est pas un chemin de ticks observe et ne prouve pas une performance. Indiquer provenance/licence du jeu dans `--source-name`/`--source-url`; repeter `--source-url` pour plusieurs sources. Les fixtures du depot sont des donnees de test synthétiques, pas des donnees de marche.

Pour le reel : terminal MT5 ouvert et connecte a un compte Demo d'abord — voir `docs/EXNESS_MT5_SETUP.md` et `docs/RUNBOOK_PROD.md`. Etat et architecture : `docs/AGENT_STATE.md`, `docs/ARCHITECTURE.md`.

## Tests

```powershell
$env:USE_FAKE_BROKER="true"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts/test_real_mt5.py        # dry-run garde
cd frontend; npm run lint; npm run build
```

La CI GitHub (`.github/workflows/ci.yml`) rejoue exactement ces etapes sur un checkout propre a chaque push sur `main` (backend compile + pytest, frontend lint + build).

## Application Windows « double-clic » (utilisateur final, sans code)

Pour un utilisateur final, le depot sert uniquement a produire un installateur Windows : l'utilisateur ne voit ni Python, ni Node, ni le code source.

- `desktop/launcher.py` : lanceur embarque (assistant Simulation / Compte reel MT5 affiche a **chaque lancement** : aucun demarrage automatique, le mode `real` n'est jamais lance sans clic explicite et confirmation ; en `--no-gui` sans `--mode`, le lanceur demarre toujours en simulation ; generation de `.env` dans `%LOCALAPPDATA%\\MarketSuperBot` sans aucun secret personnel, demarrage du serveur sur `127.0.0.1` et ouverture du dashboard). **Bilingue FR/EN** : fenetre Tk avec boutons FR/EN (choix memorise dans `%LOCALAPPDATA%\\MarketSuperBot\\language.txt`), langue resolute par `--lang` > `MSB_UI_LANG` > `language.txt` > langue de Windows > `fr`, et transmise au dashboard via `?lang=fr|en`. Icône de fenetre = logo (`desktop/assets/logo.ico` / `logo-256.png` embarques sous `assets/`). Options : `--check [--check-json fichier]`, `--mode simulation|real` (sans interface uniquement), `--data-dir`, `--port`, `--no-gui`, `--no-browser`, `--setup` (compatibilite), `--lang fr|en`.
- `desktop/marketsuperbot.spec` : bundle PyInstaller « one-folder » (`dist/MarketSuperBot/MarketSuperBot.exe`) avec le dashboard compile embarque sous `frontend_dist/` (resolu par `MSB_FRONTEND_DIR` dans `src/api/app.py`) et les logos sous `assets/` (icone de l'exe = `desktop/assets/logo.ico`).
- `desktop/installer.iss` : installeur Inno Setup 6 par utilisateur (sans droits admin), **bilingue** (French.isl / Default.isl, messages personnalises `UninstallShortcut`), icone `assets\\logo.ico`, raccourcis Bureau + menu Demarrer, sortie `release/MarketSuperBot-Setup.exe`. A la fin de l'installation ([Code], `ssPostInstall`), ecrit la langue choisie dans `%LOCALAPPDATA%\\MarketSuperBot\\language.txt` uniquement si ce fichier n'existe pas encore.
- Dashboard : traduction complete FR/EN (`frontend/src/lib/i18n.ts`, dictionnaire `frontend/src/lib/i18n.en.ts`, verification `npm run i18n:check` dans `frontend/scripts/check-i18n.mjs`). Langue initiale : `?lang=` > `localStorage` (`msb.lang`) > navigateur > `fr` ; bouton FR/EN dans la barre laterale.
- `desktop/release-windows.workflow.yml` : workflow GitHub Actions de release. Sur tag `v*` (ou lancement manuel), il construit le dashboard, le bundle, teste le binaire (bundle `--check` puis demarrage headless simulation + `/health` + page `/`), compile l'installateur, publie `MarketSuperBot-Setup.exe`, `MarketSuperBot-Portable.zip` et `SHA256SUMS.txt` dans une GitHub Release. Il est stocke ici car le jeton git local (OAuth sans scope `workflow`) ne peut pas pousser de fichier sous `.github/workflows/` : a creer une fois dans GitHub via **Add file > Create new file**, chemin `.github/workflows/release-windows.yml`, en collant le contenu de `desktop/release-windows.workflow.yml`.

```powershell
# Pre-requis local : frontend/dist compile, .venv avec les dependances + pyinstaller
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller desktop\marketsuperbot.spec --noconfirm --clean
# Smoke test du bundle (jamais le port 8000 du bot live)
.\dist\MarketSuperBot\MarketSuperBot.exe --check --data-dir "$env:TEMP\msb-check" --check-json "$env:TEMP\msb-check\check.json"
.\dist\MarketSuperBot\MarketSuperBot.exe --no-gui --no-browser --mode simulation --data-dir "$env:TEMP\msb-smoke" --port 8765
# Installateur (si Inno Setup 6 est installe ; installation par utilisateur : %LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe) :
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" desktop\installer.iss
# ou, sans droits admin : & "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" desktop\installer.iss
# Sortie : release\MarketSuperBot-Setup.exe (ignoré par git)
```

Pour publier une version : `git tag v1.1.1 && git push origin v1.1.1` — la Release apparait avec l'installateur a partager. Le depot peut rester **prive** : seul l'installateur est distribue. Guide utilisateur : `docs/GUIDE_UTILISATEUR.md`. Limite : le bot ne peut pas etre heberge sur Vercel ou un cloud web (MetaTrader 5 est un terminal Windows local) ; le dashboard est servi localement sur `127.0.0.1`, sans compte en ligne.
