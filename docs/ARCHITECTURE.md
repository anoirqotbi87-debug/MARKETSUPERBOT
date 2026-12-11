# ARCHITECTURE

```mermaid
flowchart LR
  MT5[MetaTrader 5 Exness terminal] -->|asyncio.to_thread| BR[ExnessMT5Bridge]
  BR --> ORCH[BotOrchestrator src/main.py]
  ORCH --> DATA[src/data features sans lookahead]
  DATA --> ML[src/ml LightGBM/sklearn walk-forward]
  ML --> STR[src/strategy signaux + filtres]
  STR --> RISK[src/risk RiskManager.evaluate_order]
  RISK -->|ok| BR
  ORCH --> BUS[EventBus]
  AG[src/agents Watchdog/RiskGuard/LogRetention/DocSync] --> BUS
  BUS --> API[FastAPI + WebSockets]
  API --> UI[frontend dashboard sombre]
  CORE[src/core config/Cent/state/modeles] -.-> BR & ORCH & API
```

## Flux d'un cycle (5 s)
1. `refresh_state` : compte + positions via bridge (thread dedie), conversion Cent centrale.
2. Par symbole : resolution suffixe (`c` defaut, fallback `m`/brut/liste), `symbol_select`, spec dynamique, tick.
3. Rates OHLCV -> features (passe uniquement) -> proba ML -> tendance EMA/RSI/spread/session -> Signal.
4. Si signal + running + non pause + non kill : `RiskManager.evaluate_order` (sizing tick_value, bornes, marge, DD/daily, exposition, verrous reel). Rejet publie `risk.rejected`, aucun envoi.
5. `order_check` puis un seul `order_send` (pas de retry dans le send) ; `retcode` classe, ticket/deal remontes API/WS/logs.

## Invariants
- MT5 synchrone jamais sur la boucle asyncio : toujours `asyncio.to_thread`.
- Aucun ordre sans RiskManager. Reel bloque par defaut (double flag + plafond Real Cent).
- Cent : montants MT5 en centimes (USC) ; `CentConverter` expose brut + standard partout (API `dual`, dashboard).
- Filling : bitmask `symbol_info.filling_mode` traduit IOC/FOK/RETURN (numerotations differentes), jamais le masque brut.
- Sessions/spread : filtre spread max points ; session en place minimale (structure extensible dans StrategyEngine).
