# EXNESS MT5 SETUP (Windows)

## Prerequis
1. Terminal MetaTrader 5 Exness installe (constate : `C:\Program Files\MetaTrader 5\terminal64.exe`).
2. **Ouvrir le terminal et se connecter manuellement** a un compte Demo Exness en priorite (Fichier > Login to Trade Account). Le package Python `MetaTrader5` ne cree pas la session broker a lui seul de facon fiable : il parle au terminal local deja connecte.
3. Python 3.11+ (3.12 recommande ; le defaut machine est 3.14.6 ou MetaTrader5 5.0.5735 est present). Verifier : `python -c "import MetaTrader5; print(MetaTrader5.__version__)"`.

## Installation
```powershell
Copy-Item .env.example .env
# remplir MT5_LOGIN / MT5_PASSWORD / MT5_SERVER dans .env (jamais commite)
pip install -e ".[dev]"
```
Ne jamais ecrire login/mot de passe MT5 dans le code, les docs ou Git.

## Suffixes Exness
- Standard Cent : `EURUSDc`, `XAUUSDc`, `BTCUSDc`, `US30c` (defaut `EXNESS_SYMBOL_SUFFIX=c`).
- Standard : suffixe `m` frequent ; Pro/Raw/Zero : souvent sans suffixe.
- Le bridge essaie `c`, `C`, brut, `m`, `.`, puis la liste des symboles du terminal (prefixe base + <=3 caracteres), et fait `symbol_select(symbol, True)`. Verifier le nom exact dans Market Watch si erreur `symbol_info failed`.

## Comptes Cent (USC)
- `account_info.currency` = `USC` (centimes US) : `1000 USC = 10.00 USD`. Le bot divise par 100 pour l'affichage standard, mais le **risque est calcule dans l'unite du compte** (centimes) : un risque de 0.5% sur 15 000 USC = 75 USC de budget.
- Volume Cent : dimensionner par exposition (`lots x trade_contract_size`), toujours depuis `symbol_info` reel (`volume_min/step/max`, `tick_value/size`, `point`, `stops_level`).

## Lancement
```powershell
# Mode simule sans MT5 (UI + signaux factices, OHLC genere) :
$env:USE_FAKE_BROKER="true"; python -m src.main
# API + dashboard :
$env:USE_FAKE_BROKER="true"; python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
# Reel contre terminal connecte (DRY_RUN=true par defaut dans .env : aucun envoi)
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
```
Dashboard : http://127.0.0.1:8000/

## Test reel garde
```powershell
python scripts/test_real_mt5.py
python scripts/test_real_mt5.py --live --confirm EXECUTE_DEMO --symbol EURUSD
```
Reel Cent : ajouter dans `.env` `ALLOW_LIVE_TRADING=true`, `ALLOW_REAL_CENT_TRADING=true`, `DRY_RUN=false`, plafond `REAL_CENT_MAX_LOT=0.01`, puis `--live --confirm EXECUTE_REAL_CENT`. Le script refuse sinon.

## Depannage retcodes
- `10014` volume invalide : verifier `volume_min/step` reels du symbole suffixe.
- `10015/10016` prix/stops : distance mini = `max(stops_level*point, spread)` geree par `sl_tp_prices`.
- `10019` no money : marge insuffisante (verifier `order_calc_margin`, marge libre).
- `10030` filling : ne jamais passer le bitmask brut ; le bridge traduit IOC/FOK.
- Session non prouvee (`initialize` IPC timeout) : terminal non lance/non connecte, ou mauvais `MT5_PATH`. Lancer le terminal, login, puis retester.
