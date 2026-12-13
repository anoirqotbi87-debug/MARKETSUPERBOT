# RUNBOOK_PROD — MARKETSUPERBOT (Windows / MT5 Exness)

## 0. Principes non negociables
- Aucun secret dans Git : `.env` local uniquement, `.env.example` a valeurs vides. Mot de passe en `SecretStr`, jamais logge.
- Defauts surs : `DRY_RUN=true`, `ALLOW_LIVE_TRADING=false`, `ALLOW_REAL_CENT_TRADING=false`.
- Aucun ordre reel sans `RiskManager.evaluate_order` + `order_check` MT5. Aucun retry aveugle apres `order_send`.
- Kill-Switch prioritaire : bloque toute nouvelle ouverture et toute modification SL/TP (provider reel synchronise `RiskManager` et `AppState`).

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
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
# Dashboard : http://127.0.0.1:8000/   API : /docs   WS : ws://127.0.0.1:8000/ws/telemetry
```
`start_demo.bat` fait exactement cela.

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

## 5. Raccourcis clavier (hors champs de saisie)
`Space` Start/Pause, `1`-`4` timeframes M1/M5/M15/H1, `Alt+1`-`5` onglets, `R` recentrer, `G` graphique/equite, `Alt+K` Kill-Switch (confirmation), `Esc` fermer, `?` aide.

## 6. Kill-Switch & urgence
- Bouton KILL SWITCH (double confirmation) ou `Alt+K` : coupe le trading immediatement, ne ferme pas les positions (cloture manuelle via panneau Positions ou MT5).
- RiskGuard declenche aussi le kill en cas de perte journaliere >= `MAX_DAILY_LOSS_PCT` ou drawdown >= `MAX_DRAWDOWN_PCT`.

## 7. Verification avant prod
```powershell
$env:OPENBLAS_NUM_THREADS=1; $env:OMP_NUM_THREADS=1; $env:MKL_NUM_THREADS=1; $env:USE_FAKE_BROKER=true
python -m pytest tests -q          # 16 tests (risque, Cent/Standard, niveaux, API, ML sans lookahead)
python -m ruff check src tests scripts
cd frontend; npm run build         # tsc + vite
```

## 8. Incident secret 2026-12-13
Un mot de passe MT5 reel avait ete trouve dans le working tree local de `.env.example` (modification non commitee). Historique GitHub verifie propre (version committee a valeurs vides). Fichier purge, defauts surs restaures. Recommandation : rotation du mot de passe MT5 par precaution, et ne jamais coller d'identifiants dans `.env.example`.

## 9. Limites connues
- Modele ML actuel ~50% d'accuracy : proba ~0.50 < seuil 0.62, donc pas d'ordre automatique tant qu'il n'a pas d'avantage predictif (voulu).
- Authentification API absente : service a lier sur `127.0.0.1` uniquement en l'etat ; ajouter auth avant toute exposition reseau.
- `runtime/model.pkl` et `config/runtime_config.json` sont generes localement et ignores par Git.
