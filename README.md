# MARKETSUPERBOT

Bot de trading algorithmique temps reel MetaTrader 5 (Exness, comptes Cent et Standard/Demo) : moteur non bloquant (`asyncio.to_thread` autour de `MetaTrader5`), ML sans lookahead, RiskManager obligatoire, agents autonomes (watchdog, risk guard, retention logs, doc sync), API FastAPI + WebSocket et dashboard sombre de monitoring/configuration.

## Demarrage rapide (Windows)
```powershell
Copy-Item .env.example .env   # remplir les identifiants MT5, jamais commits
pip install -e ".[dev]"
$env:USE_FAKE_BROKER="true"   # demo simulee sans terminal
python -c "import secrets; print(secrets.token_urlsafe(32))"
# Copier le token affiche dans API_ACCESS_TOKEN dans .env avant le demarrage
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
```
Dashboard : http://127.0.0.1:8000/ — Securite par defaut : `DRY_RUN=true`, live et Real Cent desactives.
`USE_FAKE_BROKER=true` est reserve aux tests fonctionnels de flux. Pour un replay paper reproductible sur donnees, configurer `PAPER_TICKS_CSV` avec un CSV horodate (`timestamp,symbol,mid[,spread_points]`) puis `USE_PAPER_BROKER=true` et `DRY_RUN=true`; trades et snapshots d'equite sont journalises dans `runtime/paper-trades.jsonl`. Sans fichier de ticks, la courbe fournie est synthetique et ne prouve aucune performance.
L'API demande un `API_ACCESS_TOKEN` aleatoire d'au moins 32 caracteres pour les donnees de compte et les commandes; le dashboard le garde uniquement dans `sessionStorage` jusqu'a la fermeture de l'onglet. Sur la boucle locale uniquement (serveur et client sur `127.0.0.1`/`localhost`, en-tete `Host` loopback et en-tete `X-MSB-Client: dashboard`), le dashboard recupere automatiquement ce jeton au chargement via `GET /api/local-session` : aucune cle n'est demandee. En cas d'acces distant (ou si le bootstrap echoue), la saisie manuelle du jeton reste le repli. `/health` reste public. Ne pas exposer l'API sur un reseau sans TLS.

Les lanceurs Windows `start_demo.bat` et `START_SUPERBOT.bat` utilisent automatiquement `.venv\Scripts\python.exe` s'il existe, verifient FastAPI et Uvicorn, demarrent le serveur s'il n'est pas deja actif (sinon ils reutilisent l'instance en cours), puis ouvrent Chrome automatiquement des que `/health` repond (script `scripts/wait_and_open_dashboard.ps1`, journal `logs/launcher.log`; `MSB_NO_BROWSER=1` desactive l'ouverture du navigateur). Ils conservent la console ouverte en cas d'erreur. `start_demo.bat` force la simulation, desactive le trading reel et Real Cent, et refuse de demarrer si un serveur repond deja sur le port 8000.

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
$env:USE_FAKE_BROKER="true"; python -m pytest -q
python scripts/test_real_mt5.py            # dry-run garde
```
