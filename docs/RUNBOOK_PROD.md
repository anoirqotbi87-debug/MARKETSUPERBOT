# RUNBOOK_PROD — MARKETSUPERBOT (Windows / MT5 Exness)

## 0. Principes non negociables
- Aucun secret dans Git : `.env` local uniquement, `.env.example` a valeurs vides. Mot de passe en `SecretStr`, jamais logge.
- Les artefacts ML pickle ne sont charges que si `ML_MODEL_SHA256` (digest de confiance configure hors du stockage modifiable du modele) correspond au fichier; un sidecar `*.sha256` peut servir de reference de saisie mais n'est jamais une racine de confiance. Sans digest configure, le modele reste decharge; ne jamais placer un modele non verifie ou modifiable dans `runtime/`.
- Defauts surs : `DRY_RUN=true`, `ALLOW_LIVE_TRADING=false`, `ALLOW_REAL_CENT_TRADING=false`.
- Ouvertures et modifications SL/TP réels : verrous `RiskManager` et `order_check` MT5 obligatoires. Aucun retry aveugle après `order_send`.
- Kill-Switch prioritaire : bloque toute nouvelle ouverture ainsi que l’assouplissement ou la suppression des SL/TP ; seules les modifications qui resserrent les niveaux sont autorisées. La fermeture d’une position reste possible pour réduire le risque (provider reel synchronise `RiskManager` et `AppState`).

## 1. Installation
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env   # laisser MT5_LOGIN vide pour reutiliser la session du terminal deja connecte
cd frontend; npm install; npm run build; cd ..
```

## 2. Demarrage sur (par defaut : simule, aucun MT5 requis)
```powershell
$env:USE_FAKE_BROKER="true"; $env:DRY_RUN="true"
# Generate a local token, then save it as API_ACCESS_TOKEN in .env.
python -c "import secrets; print(secrets.token_urlsafe(32))"
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
# Dashboard : http://127.0.0.1:8000/   API : /docs   WS : ws://127.0.0.1:8000/ws/telemetry
```
`start_demo.bat` utilise automatiquement `.venv\Scripts\python.exe` s'il existe, verifie FastAPI et Uvicorn, puis force `USE_FAKE_BROKER=true`, `DRY_RUN=true`, `USE_PAPER_BROKER=false`, `ALLOW_LIVE_TRADING=false` et `ALLOW_REAL_CENT_TRADING=false`.
`FakeBroker` reste reserve aux tests de flux; il utilise des ticks synthetiques, n'a aucune commission/slippage realiste et ne constitue pas une preuve de performance. Pour un replay paper reproductible, fournir un CSV de ticks horodates `timestamp,symbol,mid[,spread_points]` via `PAPER_TICKS_CSV`, puis activer uniquement `USE_PAPER_BROKER=true` avec `DRY_RUN=true`; le broker persiste les evenements JSONL dans `runtime/paper-trades.jsonl`, applique spread/slippage/commission et calcule P&L realise/mark-to-market. Sans CSV, il utilise une courbe synthétique de démonstration qui n'est pas une preuve de performance. Si `DRY_RUN=false`, le demarrage paper echoue ferme.
Un `API_ACCESS_TOKEN` aleatoire d'au moins 32 caracteres est obligatoire avant le demarrage : `/health` reste public, tandis que les routes d'etat/configuration, toutes les mutations et `/ws/telemetry` exigent le bearer token. Le dashboard le demande et le conserve dans `sessionStorage` uniquement pour l'onglet courant. Le WebSocket attend un premier message JSON `{"type":"auth","token":"..."}` avant d'envoyer toute telemetrie. Garder l'API sur loopback; toute exposition distante exige TLS et un proxy/configuration securisee.

Replay historique hors broker (simulation locale, aucune connexion MT5) :
```powershell
$env:USE_FAKE_BROKER="true"; $env:USE_PAPER_BROKER="false"; $env:DRY_RUN="true"
$env:ALLOW_LIVE_TRADING="false"; $env:ALLOW_REAL_CENT_TRADING="false"
python scripts/replay_paper.py --csv data\history.csv --trades-out runtime\replay.jsonl `
  --report-out runtime\replay-summary.json --source-name "Provider / dataset / version" `
  --source-url "URL publique 1" --source-url "URL publique 2 si applicable"
```
CSV accepte `timestamp,symbol,mid` ou `timestamp,symbol,open,high,low,close`; `spread_points` est facultatif. Une colonne explicite `signal` (`BUY`/`SELL`) peut definir l'entree au prix d'ouverture; aucune strategie n'est inferee. Le rapport persistant inclut couts, mark-to-market, drawdown, exposition et P&L. OHLC est developpe par un chemin fixe open-low-high-close (hypothese, pas ticks observes); swaps/financement sont exclus. Fournir un dataset dont les termes autorisent cet usage et conserver sa provenance. Les fixtures/tests synthétiques ne sont pas des donnees de marche ni des preuves de performance.

## 3. Demarrage reel controle (Demo d'abord)
1. Terminal MT5 Exness ouvert et connecte manuellement au compte vise (Demo en premier).
2. `.env` : `DRY_RUN=false`, `USE_FAKE_BROKER=false`, `ALLOW_LIVE_TRADING=true` seulement au moment du test reel ; pour un vrai compte Cent ajouter `ALLOW_REAL_CENT_TRADING=true` (plafond `REAL_CENT_MAX_LOT`, compteur `REAL_CENT_MAX_TRADES`).
3. Compte Standard : devise `USD` -> echelle 1 (le suffixe `c` des symboles demo ne rend PAS le compte Cent ; la detection Cent repose sur la devise `USC` etc.).
4. Compte Real Cent : devise `USC`, echelle 100, double affichage brut/standard partout (KPI, PnL, impact SL/TP).
5. Lancer `START_SUPERBOT.bat` (ne force aucun flag live : tout vient de `.env`).
6. Verifier : `/health` (`mt5_connected=true`), WS `init`+`candles`, aucun ordre tant que le modele ML est sous le seuil (comportement attendu).

Test reel garde (micro-lot, Demo prioritaire) :
```powershell
python scripts/test_real_mt5.py                                     # dry-run, aucun ordre
python scripts/test_real_mt5.py --live --confirm EXECUTE_DEMO       # demo uniquement
python scripts/test_real_mt5.py --live --confirm EXECUTE_REAL_CENT  # reel Cent + doubles flags .env
```

## 4. SL/TP interactif (dashboard)
- Glisser la ligne SL (rouge) ou TP (verte) d'une position sur le graphique : apercu d'impact estime (perte/profit, double echelle si Cent).
- Relacher = `POST /api/positions/{ticket}/levels` (optimiste cote UI) ; evenements WS `POSITION_LEVELS_PENDING` puis `POSITION_LEVELS_UPDATED` (confirme) ou `POSITION_LEVELS_REJECTED` (rollback visuel automatique sur les anciens niveaux).
- Validation serveur : direction SL/TP coherente, distance >= `stops_level`, `order_check` avant envoi.
- Ordres automatiques : les points SL/TP configures sont la **reference Forex** ; `Settings.points_for_symbol()` derive les points par classe d'actif avant envoi (voir section 11).

## 5. Raccourcis clavier (hors champs de saisie)
`Space` Start/Pause, `1`-`4` timeframes M1/M5/M15/H1, `Alt+1`-`5` onglets, `R` recentrer, `G` graphique/equite, `Alt+K` Kill-Switch (confirmation), `Esc` fermer, `?` aide.

## 6. Kill-Switch & urgence
- Bouton KILL SWITCH (double confirmation) ou `Alt+K` : coupe le trading immediatement, ne ferme pas les positions (cloture manuelle via panneau Positions ou MT5).
- RiskGuard declenche aussi le kill en cas de perte journaliere >= `MAX_DAILY_LOSS_PCT` ou drawdown >= `MAX_DRAWDOWN_PCT`.

## 7. Verification avant prod
```powershell
$env:OPENBLAS_NUM_THREADS=1; $env:OMP_NUM_THREADS=1; $env:MKL_NUM_THREADS=1; $env:USE_FAKE_BROKER=true
python -m pytest tests -q          # 19 tests (risque, Cent/Standard, niveaux, API, ML sans lookahead, calibrage SL/TP par classe)
python -m ruff check src tests scripts
cd frontend; npm run build         # tsc + vite
```

## 8. Incident secret 2026-12-13
Un mot de passe MT5 reel avait ete trouve dans le working tree local de `.env.example` (modification non commitee). Historique GitHub verifie propre (version committee a valeurs vides). Fichier purge, defauts surs restaures. Recommandation : rotation du mot de passe MT5 par precaution, et ne jamais coller d'identifiants dans `.env.example`.

## 9. Limites connues
- Modele ML actuel ~50% d'accuracy : proba ~0.50 < seuil 0.62, donc pas d'ordre automatique tant qu'il n'a pas d'avantage predictif (voulu).
- L'API utilise un bearer token statique partage (`API_ACCESS_TOKEN`) ; le garder secret, le renouveler en cas d'exposition, et ne pas exposer le service hors loopback sans TLS et controles de proxy adaptes.
- `runtime/model.pkl` et `config/runtime_config.json` sont generes localement et ignores par Git.

## 10. Protocole de reouverture Demo (semaine, marche ouverte)
Etape 1 — Rotation SEC-001 et `.env` local (cote utilisateur) :
1. Changer le mot de passe MT5 dans l'espace client Exness (rotation recommandee apres l'incident secret du 2026-12-13).
2. Creer le `.env` local depuis `.env.example` : `Copy-Item .env.example .env`. Laisser `MT5_LOGIN`/`MT5_PASSWORD`/`MT5_SERVER` vides pour reutiliser la session du terminal deja connecte (recommande) ; ne jamais committer `.env`.
3. Verifier que `ALLOW_LIVE_TRADING=false` et `ALLOW_REAL_CENT_TRADING=false` restent dans `.env` pour ce test Demo.
4. Ouvrir le terminal MT5 sur le compte Demo vise, trading algorithmique active.
5. Verifier que le trading algorithmique est autorise dans MT5 (`Outils > Options > Conseillers experts > Autoriser le trading algorithmique`) et qu'aucun processus orphelin n'occupe le port 8000 (API strictement sur `127.0.0.1`).

Etape 2 — Cycle reel complet Demo (`open/modify/close`) :
```powershell
python scripts/test_real_mt5.py --live --confirm EXECUTE_DEMO
```
**Resultat confirme le 2026-12-14 (lundi, marche ouverte ; compte 473181701, serveur `Exness-MT5Trial16`, DEMO, devise USD, symbole resolu `EURUSDm`, point 1e-05, spread 6 pts)** : `open ok=True` (retcode 10009, ticket 2434035354, prix 1.07471, micro-lot `volume_min=0.01`, SL/TP calibres Forex 150/300 via `points_for_symbol`) ; `modify (widen)` ±20 pts `ok=True` (retcode 10009) ; tentative invalide (SL au-dessus de l'ask sur BUY) rejetee **avant envoi** (`sl_direction_invalid_buy_requires_sl_below_entry`, retcode interne 1) ; `close ok=True` (retcode 10009) ; historique deals (1 jour) = 4 sur les deux cycles ; **aucune position orpheline**. Echec `10018 Market closed` hors horaires de marche = environnement, pas un bug : rejouer pendant les heures de marche du symbole. Le script refuse tout compte reel sans `EXECUTE_REAL_CENT` + doubles verrous `.env` (ne pas utiliser pour ce protocole). `EXECUTE_REAL_CENT` reste strictement conditionné à une validation explicite séparée, après succès complet sur Démo.

Etape 3 — Verification dashboard en conditions reelles :
```powershell
$env:USE_FAKE_BROKER="false"; $env:DRY_RUN="false"
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
cd frontend; npm run dev -- --host 127.0.0.1 --port 5173
```
Verifier : `/health` (`mt5_connected=true`, `bot_state=RUNNING`), WS `/ws/telemetry` (`init`/`candles`/`tick`), KPI et courbe d'equity alimentes par le compte Demo reel. Puis sur une position Demo ouverte par le script ou manuellement dans MT5 : (a) drag SL/TP valide -> `POSITION_LEVELS_UPDATED`, divergents confirmes cote serveur ; (b) drag invalide (ex. SL place entre entree et prix courant sur un BUY, distance < `stops_level`) -> rejet `10016 STOPS_LEVEL_VIOLATION` + `POSITION_LEVELS_REJECTED` + rollback visuel sur les anciens niveaux ; (c) bouton KILL SWITCH (ou `Alt+K`) -> `health.kill_switch=true`, blocage des ouvertures et des modifications SL/TP ; desactiver via le meme bouton puis relancer via Start.

**Verification dashboard effectuee le 2026-12-14** (backend Mock sur `127.0.0.1:8000`, arret propre, port libere verifie) : `GET /health` OK (`kill_switch=false` au demarrage) ; `GET /api/config` expose la table `calibration` complete (`FOREX 150/300`, `METALS 500/1000`, `CRYPTO 15000/30000`, `OTHER 150/300`) ; Kill-Switch ON → `{"ok":true,"kill_switch":true}` et `/health` passe a `running=false, kill_switch=true`, OFF restaure ; `POST /api/positions/987654321/levels` invalide (SL 1.09 au-dessus du bid) → `ok=false`, retcode **10016** `STOPS_LEVEL_VIOLATION`, `rollback_to={"sl":1.083,"tp":1.087}` (mecanisme dont beneficie le rollback visuel du `ChartPanel`). Serveur arrete apres test, port `8000` libre confirme.

## 11. Calibrage SL/TP par classe d'actif
Les reglages `STOP_LOSS_POINTS`/`TAKE_PROFIT_POINTS` (defaut 150/300) sont la reference **Forex** (point 0.00001 : 150 pts = 0.0015). `src/core/asset_class.py` derive les points par symbole (`Settings.points_for_symbol`), appliques par l'orchestrateur (`src/main.py`), le script de test (`scripts/test_real_mt5.py`) et exposes au dashboard (table `calibration` de `GET /api/config`, champs de surcharge dans ConfigPanel) :

| Classe | Classification | Defaut SL/TP (points) | Exemple (point 0.01) |
|---|---|---|---|
| Forex | paires 6 lettres (EURUSD, GBPJPY...) | 150 / 300 (reference, inchange) | — (point 0.00001 : 0.0015 / 0.0030) |
| Metaux | XAU, XAG, XPT, XPD | 500 / 1000 (x500/150, x1000/300) | XAUUSD : SL 5.00 / TP 10.00 |
| Crypto | BTC, ETH, LTC, XRP, SOL... | 15000 / 30000 (x100) | BTCUSD : SL 150 / TP 300 |
| Autre | indices et inconnus (US30...) | 150 / 300 (repli Forex) | verifier `stops_level` de la spec |

Regles : ajuster la reference Forex met a l'echelle les autres classes proportionnellement ; surcharges explicites optionnelles `METALS_STOP_LOSS_POINTS`, `METALS_TAKE_PROFIT_POINTS`, `CRYPTO_STOP_LOSS_POINTS`, `CRYPTO_TAKE_PROFIT_POINTS` (vides = derivation automatique, champs equivalents dans ConfigPanel). `RiskManager.evaluate_order` rejette tout SL/TP dont la distance en points est inferieure a `stops_level` (`sl_too_close_stops_level`), en plus du controle de spread existant. Retrocompatibilite : un `config/runtime_config.json` sans les nouvelles cles reste valide (surcharges `None`).

## 12. Checklist stricte de pre-production & passage en compte reel
**Etat actuel (2026-12-14)** : cycle Demo reel complet valide (open/modify/close, rejet pre-envoi, rollback API 10016, Kill-Switch, port libere) ; `pytest` 19/19, `ruff` clean, `npm run build` OK ; `ALLOW_LIVE_TRADING=false`, `ALLOW_REAL_CENT_TRADING=false` ; API sur `127.0.0.1` uniquement.

- [ ] **Rotation du mot de passe MT5 (SEC-001)** confirmee par l'utilisateur apres l'incident secret du 2026-12-13. Aucun test reel sur compte reel avant cette confirmation.
- [ ] **`.env` local present et gitignore** : cree depuis `.env.example` (`Copy-Item .env.example .env`), verifie absent du depot (`git ls-files`) et couvert par `.gitignore` ; aucun secret dans les fichiers suivis.
- [ ] **Acces API securise** : `API_ACCESS_TOKEN` aleatoire configure, jamais commite ni journalise ; API liee a `127.0.0.1` (`uvicorn --host 127.0.0.1 --port 8000`) ; toute exposition distante exige TLS.
- [ ] **Port 8000 libre** avant demarrage (`Get-NetTCPConnection -LocalPort 8000`) ; aucun processus orphelin.
- [ ] **Terminal MT5 connecte au bon compte** et trading algorithmique active (`Outils > Options > Conseillers experts > Autoriser le trading algorithmique`).
- [ ] **Verrou reel explicite** : `ALLOW_LIVE_TRADING=true` dans `.env` uniquement au moment du test reel controle ; pour un compte **Real Cent** ajouter `ALLOW_REAL_CENT_TRADING=true` (avec plafonds `REAL_CENT_MAX_LOT` / `REAL_CENT_MAX_TRADES`).
- [ ] **Confirmation explicite separee** : `python scripts/test_real_mt5.py --live --confirm EXECUTE_REAL_CENT` uniquement apres succes complet sur Demo et validation explicite de l'utilisateur ; micro-lots d'abord, verification des deals dans MT5.
- [ ] **Apres le test reel** : Kill-Switch active si anomalie, positions fermees ou supervisees manuellement, port libere, retour des verrous a `false` si le mode reel n'est pas maintenu.

## 13. Plafonds journaliers, marge et spread par classe (P1a/P1b/P2, 2026-12-14)

- **Budget de risque strict** : `RiskManager.evaluate_order` refuse une perte nominale ou stressée supérieure au budget, y compris après l'override du lot minimum et le plafond Real Cent. Le lot minimum ne bénéficie plus d'une tolérance de 1,5x ; un `loss_per_lot` nul ou invalide est refusé. Le stress utilise le spread effectif (ou celui de la spec), avec `gap_points` et `commission_per_lot` fournis par l'appelant. `MAX_TOTAL_LOTS` est appliqué séparément à chaque classe d'actif via `classify_symbol`, au lieu d'additionner des lots Forex, métaux et crypto.
- **Coûts d'entraînement explicites** : avant `python scripts/train_model.py`, renseigner `ML_COMMISSION_BPS` (par côté), `ML_SLIPPAGE_POINTS` (par fill) et `ML_SWAP_PER_LOT` (swap total pour la durée de détention prévue). Le script refuse de démarrer si l'une de ces hypothèses est absente. Le coût converti en unités de prix comprend spread, slippage aller-retour, commission aller-retour et swap ; `ML_SWAP_PER_LOT=0` est une hypothèse explicite d'absence de swap, pas une omission silencieuse. La promotion exige désormais les gates pooled, par symbole et par fold ; `MLModel.train_walk_forward(..., path=...)` exige aussi un coût explicite et ne sauvegarde pas un modèle qui échoue au gate.

- **Comptage des trades du jour (P1a)** : le plafond `REAL_CENT_MAX_TRADES` (et le compteur affiche) ne reposent plus uniquement sur les trades emis par le bot. A chaque cycle (`refresh_state`) et avant chaque decision (`execute`), le bot synchronise `RiskManager.external_trades_today` depuis l'historique de deals MT5 (`history_deals_get`, deals d'entree `ENTRY_IN` depuis minuit UTC du jour ancre, **tous magics confondus** : trades manuels et autres EA inclus ; le detail `bot_entry` par magic du bot est aussi expose par le bridge). Le cap compare `max(trades_today_bot, external_trades_today)`. Rollover UTC : ancres (`day_start_equity`, pic, compteur externe) et `trades_today` sont reinitialises au changement de date UTC. Si l'historique est indisponible (terminal sans historique charge, `dry_run`, erreur), le repli est le compteur bot seul — le bot (`FakeBroker`) enregistre ses fills simules de la meme maniere. Precaution : un trade manuel pendant la session consomme donc le plafond Real Cent du compte ; c'est le comportement voulu (aucun contournement silencieux).
- **Regle de marge exacte (P1b)** : soit `margin_used` = marge deja engagee par les positions ouvertes (`AccountState.margin`), `margin_free` = marge libre avant l'ordre, `margin_new` = marge requise estimee pour l'ordre envisage (`order_calc_margin`). `usage_after = (margin_used + margin_new) / (margin_used + margin_free) * 100`. L'ordre est rejete si `usage_after > MAX_MARGIN_USAGE_PCT` (defaut 30 %) avec motif `margin_usage_after X% > 30% (used=... est=... free=...)` ; rejet explicite `insufficient_margin` si `margin_free <= 0` et `margin_new > 0`. L'ancienne formule (`margin_new / margin_free`) est abandonnee : elle autorisait des engagements repetes de 30 % de la marge libre residuelle. Note : `MAX_MARGIN_USAGE_PCT` est desormais un plafond de portefeuille (positions existantes incluses) — si des positions pre-existantes depassent deja le seuil, tout nouvel ordre est refuse tant qu'elles ne sont pas fermees/reduites.
- **Spread maximal par classe (P2)** : les points de spread ne sont pas comparables entre classes (EURUSDm ~6 pts avec point 1e-5 ; XAUUSDm ~200 pts avec point 1e-2 ; BTCUSDm ~640 pts avec point 1e-2). Resolution (`Settings.max_spread_for_symbol`) : `MAX_SPREAD_POINTS` (defaut 300) pour Forex/Autre ; surcharges optionnelles `MAX_SPREAD_POINTS_METALS` / `MAX_SPREAD_POINTS_CRYPTO` (vides dans `.env.example` = repli sur le global ; bornes 0-100000 comme le global) exposees aussi dans l'API (`BotConfigPayload`) et ConfigPanel. Le filtre s'applique **deux fois** : signaux (`spread_too_high`) et `RiskManager.evaluate_order` (`max_spread ... > ...`). Valeurs indicatives avant tout trading reel sur ces classes (a mesurer sur le spread median historique du terminal, pas sur un tick instantane) : metaux ~300-500 pts (1.5-2.5x le spread typique XAUUSDm), crypto ~1000-1500 pts (1.5-2.3x BTCUSDm) ; ne jamais relever ces seuils pour « forcer » un signal ML — le gate ML (AUC > 0.55 + esperance nette > 0) reste non franchi au 2026-12-14, donc aucun de ces symboles n'est apte au trading automatique reel en l'etat. Un `config/runtime_config.json` sans les nouvelles cles reste valide (surcharges `None` -> repli global).
