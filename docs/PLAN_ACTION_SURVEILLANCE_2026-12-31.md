# Plan d'actions et de surveillance — essai 15 jours (31/12/2026 → 15/01/2027)

- **Demande propriétaire** : « je suis d'accord, commence et mets en place un plan d'actions et de surveillance pour les deux premières semaines, avec suivi de perf et rapport complet dans 15 jours. »
- **Période** : 31/12/2026 (J0) → 15/01/2027 (J15). Rapport complet attendu le **15/01/2027**.
- **Objectif** : améliorer le winrate et l'espérance sans augmenter le risque ni casser le trading 24 h/24.
- **Méthode** : un seul lot de réglages conservateurs pour toute la période, aucun autre changement de seuil avant le rapport J15 ; surveillance en lecture seule ; rapport final comparé à la baseline et au backtest.

## 1. Décisions et configuration d'essai

Le lot est **conservateur** : il filtre davantage les entrées et plafonne l'exposition ; il ne relève aucun seuil de risque, aucun lot, aucune cible.

| Paramètre | Avant | Essai 15 jours | Justification |
|---|---:|---:|---|
| `SIGNAL_ADX_MIN` | 15 | **20** | Combo H1 + ADX 20 + SL 2,5 ATR : backtest 90 j 24 h = **45,9 %** / **+0,001 R** / n=3 509 / DD 64,5 R, contre base 31,2 % / −0,073 R / n=8 998. H1 et SL 2,5 sont déjà actifs dans le template. |
| `MAX_POSITIONS_PER_SYMBOL` | 3 | **1** | Coupe les grappes corrélées observées en live : 3 SL BTC en 9 min, 6 SL AUD en 5 min ; BTC = −14,34 USD sur 6 trades. |
| `MAX_SPREAD_POINTS_CRYPTO` | 700 | **650** | Relevé de 500 à 650 le 31/12/2026 à la demande du propriétaire pour laisser passer les trades BTCUSDm quand le spread reste sous 650 pts (spread BTC extrême mesuré 640 pts en live) ; spreads FX 20 et métaux 300 inchangés. |

**Inchangés pendant tout l'essai** : `SIGNAL_H1_TREND_FILTER=true`, `SIGNAL_ATR_SL_MULT=2.5`, `SIGNAL_ATR_TP_MULT=3.0`, session `0`–`24` (24 h/24, aucune coupure après minuit), `ML_THRESHOLD=0.62`, `RISK_PER_TRADE_PCT=0.5`, `RISK_MIN_LOT_MAX_PCT=1.6`, `ALLOW_MIN_LOT_OVERRIDE=false`, `MAX_TOTAL_LOTS=0.75`, `MAX_STRATEGY_LOTS=0.10`, `REAL_CENT_MAX_LOT=0.01`, `REAL_CENT_MAX_TRADES=120`, `RISK_BOT_MAX_DAILY_LOSS_PCT=10`, `RISK_BOT_MAX_DRAWDOWN_PCT=20`, `RISK_BOT_MAX_CONSECUTIVE_LOSSES=4`, `ACCOUNT_KILL_MARGIN_LEVEL_PCT=200`, `ACCOUNT_KILL_EQUITY_DROP_PCT=50`, `LOSS_COOLDOWN_MINUTES=15`, `SIGNAL_MAX_SPREAD_ATR_PCT=0`, `SYMBOLS` (9 symboles).

**Non retenus pour l'essai** : couper la soirée 18–24 Paris (bien que meilleure en backtest, contraire au 24 h/24), filtre de session 07–17 UTC, scalp/TP 2,0/BE, nouveau modèle ML, hausse de risque, changement du suffixe `EXNESS_SYMBOL_SUFFIX` à l'aveugle.

### Activation — limite importante

- Les modifications sont dans `desktop/launcher.py::build_env_text` (dépôt git), **pas dans `.env`** (interdit).
- **Rebuild local v1.5.3 effectué le 31/12/2026** (commit `ade4b5b`, merge `7b3ec12`) : Setup, ZIP portable et SHA256 livrés dans `C:\Users\Anoir\Desktop\MarketSuperBot_v1.5.3\`. Ce build embarque le profil d'essai et le reset ciblé des SL consécutifs.
- **L'exécutable installé v1.5.2 reste l'ancien template** (ADX 15, 3 positions/symbole, crypto 700) tant que le propriétaire n'installe pas le Setup v1.5.3 et ne relance pas l'application au moment sûr (aucune position ouverte) ; l'installation/relance n'a pas été faite par l'agent.
- L'agent ne redémarre pas l'application, ne lance pas l'installateur, ne touche ni `.env`, ni MT5, ni les positions, ni le kill-switch.

## 2. Baseline au 31/12/2026 (J0)

- **Compte** : DEMO Exness-MT5Trial16, login 473181701, USD ; equity/solde **178,14 USD** ; `day_start_equity=182,61` ; `daily_pnl=-4,47` ; `bot_pnl_today=-11,14` ; drawdown bot **7,29 %** ; `bot_consecutive_losses=6` / seuil 4 ; `bot_state=PAUSED` à 12:22 ; `kill_switch=false` ; 0 position ; MT5 connecté.
- **Scanner (cumul instance)** : scanned 12 978, executed 23, rejected 11 563, blocked 1 392, failed 0 ; top rejets : `adx_below_min` 4 170, `max_positions_reached` 2 593, `no_direction` 2 533, `h1_trend_conflict` 1 323, `one_entry_per_bar` 1 194, `risk_budget` 934, `loss_cooldown` 198.
- **Performance live réalisée** (rapport 31/12, MT5 lecture seule, 55 trades bot clôturés) : **18 W / 37 L = 32,7 %**, net **−21,86 USD**, 36 SL / 17 TP / 2 fermetures manuelles ; BTC −14,34 USD (0/6).
- **Backtest 90 j** : base 24 h 31,2 % / −0,073 R (n=8 998) ; combo H1+ADX20+SL2,5 24 h **45,9 % / +0,001 R** (n=3 509, DD 64,5 R) ; après minuit 00–08 Paris combo 45,7 % / +0,006 R (n=1 458) ; soirée 18–24 Paris combo 41,7 % / −0,117 R.
- **Seuil de rentabilité théorique** avec SL 2,5 / TP 3,0 : environ **45,5 % de réussite** avant coûts (RR 1,2). Objectif de l'essai : ≥ 46 % et espérance > 0 ; tolérance minimale −0,02 R.

## 3. Suivi de performance

### 3.1 Outil existant (lecture seule)

- `scripts/hourly_perf_snapshot.py` (non modifié) interroge l'API locale et écrit dans `runtime/automations/perf/` (`snapshots/`, `history.jsonl`, `latest.json`, `LATEST.md`). Il collecte : santé, compte, P&L bot/jour, drawdown, SL consécutifs, positions, scanner et rejets, logs, alertes, git.
- Pour le rapport final, les trades clôturés sont relus via `MetaTrader5.history_deals_get` en **lecture seule**, comme pour le rapport du 31/12.

### 3.2 Relevé quotidien (08:30 Europe/Paris, 01/01 → 15/01)

Renseigner `C:\Users\Anoir\Desktop\MarketSuperBot\SUIVI_PERF_TRIAL_2027-01-15.md` avec :

1. **Config active** : version app, `SIGNAL_ADX_MIN`, `MAX_POSITIONS_PER_SYMBOL`, `MAX_SPREAD_POINTS_CRYPTO`, H1, SL/TP, session, ML. Signaler immédiatement tout écart avec le tableau §1 (« profil d'essai non actif » si l'app tourne encore avec 15 / 3 / 700).
2. **État service** : `running`, `bot_state` (`RUNNING`/`PAUSED`/`KILL_SWITCH_ACTIVE`), `kill_switch`, `mt5_connected`, `ping_ms`, 0 position sans SL/TP.
3. **Compte et risque** : equity, solde, `daily_pnl`, `bot_pnl_today`, drawdown bot, `bot_consecutive_losses` / 4, positions (bot / manuelles).
4. **Activité** : delta `scanned`, `executed`, `blocked`, `rejected`, `failed`, rejets clés (`adx_below_min`, `max_positions_reached`, `spread_too_high`, `loss_cooldown`, `risk_budget`), présence d'exécutions la nuit (00–08 Paris) pour vérifier le 24 h/24.
5. **Trades clôturés** (quand disponible, lecture MT5) : n, W/L, winrate, net USD, TP/SL, spread moyen BTCUSD, perte max par grappe/symbole.
6. **Alertes / incidents** : logs, erreurs, coupures, veille du PC, redémarrage, dépôt/retrait manuel.
7. **Verdict du jour** : OK / vigilance / critique, avec une phrase.

### 3.3 Alertes à signaler immédiatement (sans action automatique)

- Kill-switch actif, bot en `PAUSED` par gel SL consécutifs ≥ 4, ou bot arrêté > 4 h hors veille planifiée.
- MT5 déconnecté > 15 min, API injoignable, positions sans SL/TP, erreur critique répétée.
- Perte journalière bot > **8 %** (garde-fou à 10 %), drawdown bot > **15 %** (garde-fou à 20 %), ou 2 SL consécutifs sur un même symbole dans la même heure.
- Écart de config vs profil d'essai, ou `.env` modifié.
- **Aucun reset, reprise, fermeture de position, redémarrage ou modification de config par l'automatisation.** Le propriétaire agit via le dashboard (bouton Reset SL consécutifs puis Start, etc.).

## 4. Calendrier et jalons

| Date | Jalon | Actions |
|---|---|---|
| 31/12/2026 (J0) | Mise en place | Commit/merge du profil d'essai et rebuild local v1.5.3 livré sur le Bureau ; **le propriétaire** installe le Setup v1.5.3, relance l'app au moment sûr, vérifie la config active, remet à zéro les SL consécutifs si besoin et clique sur Start ; désactive la veille Windows ; snapshot de référence. |
| 01/01 → 06/01 | Semaine 1 | Relevé quotidien 08:30 ; laisser tourner 24 h/24, aucun changement de réglage. |
| 07/01/2027 (J7) | Checkpoint mi-parcours | Point quantitatif et technique : n trades, winrate, expectancy, DD, alertes, config. **Go pour continuer** si aucun critère critique ; **arrêt/rollback** si kill-switch, DD > 15 %, perte jour > 8 % ou incident bloquant. |
| 08/01 → 14/01 | Semaine 2 | Relevé quotidien 08:30 ; aucun nouveau réglage. |
| 15/01/2027 (J15) | Rapport complet | Produire `C:\Users\Anoir\Desktop\MarketSuperBot\RAPPORT_PERF_2027-01-15.md` avec décision keep / ajustement / rollback. |

## 5. Critères Go / No-Go au 15/01/2027

### Go — conserver le profil
- Config d'essai réellement active pendant la période (au moins 10 jours pleins après activation) ; aucun écart non documenté.
- **n ≥ 30 trades clôturés** ; winrate **≥ 42 %** (objectif ≥ 46 %), expectancy **≥ −0,02 R** (objectif > 0) ; net USD ≥ baseline ajustée de la période (hors dépôt/retrait).
- Aucun kill-switch ; drawdown bot ≤ **12 %** ; perte journalière bot ≤ **8 %** ; aucune grappe > 1 position par symbole ; aucun trade BTCUSD avec spread > 500 pts ; pas d'incident technique bloquant > 2 h hors veille.
- Les heures 00–08 Paris restent tradées (coefficient 24 h/24 respecté).

### No-Go / rollback ou prolongation
- Kill-switch déclenché, ou perte jour > 8 %, ou drawdown bot > 15 % → **rollback** vers le profil précédent (ADX 15, 3 positions/symbole, crypto 700) et analyse.
- n ≥ 30 et winrate < 35 % ou expectancy < −0,05 R → **rollback**.
- 4 SL consécutifs répétés (≥ 2 fois) ou 2 SL sur un même symbole dans la même heure → suspension de l'essai et analyse ciblée.
- n < 30 à J15 → **prolonger l'observation** sans conclure (pas de nouveau réglage).

## 6. Livrables du rapport J15

`C:\Users\Anoir\Desktop\MarketSuperBot\RAPPORT_PERF_2027-01-15.md` :
1. Résumé exécutif et décision (keep / ajuster / rollback).
2. Config active vs profil d'essai, chronologie d'activation et incidents.
3. Performance de la période : equity, P&L, drawdown, n trades, W/L, winrate, expectancy R, TP/SL, durée.
4. Ventilation par symbole, par heure de Paris (dont 00–08), par spread BTCUSD.
5. Comparaison baseline 31/12, backtest combo et objectifs Go/No-Go.
6. Anomalies / logs / veille PC / erreurs.
7. Limites statistiques et recommandation pour la suite (sans empiler les changements).
8. Traçabilité : commits, tests, fichiers, commandes de lecture seule.

## 7. Sécurité et contraintes respectées

- Aucune modification de `.env` (dépôt ou application), du kill-switch, des positions, de MT5, de l'application en cours, ni de l'automatisation horaire existante.
- Aucun POST/PUT/PATCH/DELETE vers l'API ; aucun redémarrage/arrêt/installation par l'agent ; le rebuild local v1.5.3 a été produit hors instance live.
- Aucun seuil de risque augmenté ; aucun commit de `runtime/`, `logs/`, `dist/`, `build/`, `release/`, `.env`.
- Les livrables de suivi et le rapport final sont écrits hors dépôt dans `C:\Users\Anoir\Desktop\MarketSuperBot\`.
