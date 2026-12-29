# MARKETSUPERBOT Dashboard Contract

## Overview
Real-time trading dashboard for Exness MT5 (Real Cent / Demo / Standard) with WebSocket telemetry streaming, REST API, and institutional-grade UI.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                      Frontend (React + TS)                      │
│  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐ ┌───────────┐ │
│  │ CommandBar  │ │   KPI Bar   │ │ ChartPanel  │ │ Positions │ │
│  └─────────────┘ └─────────────┘ └─────────────┘ └───────────┘ │
│  ┌─────────────┐ ┌─────────────┐                             │
│  │ ConfigPanel │ │ LogsPanel   │                             │
│  └─────────────┘ └─────────────┘                             │
│                          │                                     │
│                    Zustand Store                               │
│                          │                                     │
│                    WebSocket Client                            │
└──────────────────────────┼────────────────────────────────────┘
                           │ WS /ws/telemetry
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│                      Backend (FastAPI)                          │
│  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐ ┌───────────┐ │
│  │   Routes    │ │  Provider   │ │   Schemas   │ │  WebSocket│ │
│  └─────────────┘ └─────────────┘ └─────────────┘ └───────────┘ │
│                          │                                     │
│              TelemetryProvider (Interface)                      │
│                          │                                     │
│              MockExnessCentStream (Default Impl)                │
└─────────────────────────────────────────────────────────────────┘
```

## TelemetryProvider Interface

```python
class TelemetryProvider(ABC):
    async def start() -> None
    async def stop() -> None
    def get_account_snapshot() -> AccountSnapshot
    def get_system_health() -> SystemHealth
    def get_positions() -> List[PositionItem]
    def get_candles(symbol: str, timeframe: str, count: int) -> List[CandlePoint]
    def get_signals(symbol: str, count: int) -> List[SignalMarker]
    def get_logs(count: int) -> List[LogEntry]
    def get_config() -> BotConfigPayload
    async def set_config(config: BotConfigPayload) -> bool
    async def control_start() -> bool
    async def control_pause() -> bool
    async def control_kill_switch(activate: bool) -> bool
    async def close_position(ticket: int) -> bool
    async def close_all_positions() -> bool
    async def modify_position_levels(request: ModifyLevelsRequest) -> ModifyLevelsResponse
    def subscribe(callback) -> None
    def unsubscribe(callback) -> None
```

## Default Implementation: MockExnessCentStream

Simulates Exness Real Cent account (`currency="USC"`, `cent_scale=100.0`):
- Symbols: `EURUSDc`, `XAUUSDc`, `BTCUSDc`
- Real-time ticks (100-300ms intervals)
- OHLCV candles (1-min resolution)
- ML signals with confidence/regime
- 4 Agents: HealthWatchdog, RiskGuard, LogRetention, DocSync
- Position PnL updates (1s interval)
- Structured logs (INFO/WARN/ERROR/RISK/TRADE)

## REST Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Health check |
| GET | `/api/state` | Full state snapshot |
| GET | `/api/config` | Current configuration |
| POST | `/api/config` | Update configuration (saves to `config/runtime_config.json`) |
| POST | `/api/control/start` | Start bot |
| POST | `/api/control/pause` | Pause bot |
| POST | `/api/control/kill-switch` | Activate/deactivate kill switch `{activate: bool}` |
| POST | `/api/positions/{ticket}/close` | Close specific position |
| POST | `/api/positions/close-all` | Close all positions |
| POST | `/api/positions/{ticket}/levels` | Modify SL/TP (`ModifyLevelsRequest` avec `ticket`, `request_id`, `sl`, `tp`) -> `ModifyLevelsResponse` (`ok`, `rollback_to`, `impact`) ; rejet = rollback UI sur `rollback_to` |
| GET | `/api/health` | Alias de `/health` |
| POST | `/api/positions/{ticket}/levels` | Modify SL/TP for position (with impact estimate & rollback) |

## WebSocket Protocol

**Connection**: `ws://host:port/ws/telemetry`

**Messages** (JSON):
```json
{
  "topic": "init|account|health|positions|candle|signal|log|config|tick",
  "payload": {},
  "timestamp": "ISO8601"
}
```

**Topics**:
- `init` - Initial state on connect
- `account` - AccountSnapshot updates
- `health` - SystemHealth updates
- `positions` - Full positions array
- `candle` - Single CandlePoint `{symbol, time, open, high, low, close, volume}`
- `signal` - Single SignalMarker `{symbol, time, signal, confidence, regime}`
- `log` - Single LogEntry
- `config` - BotConfigPayload updates
- `tick` - Raw tick `{symbol, bid, ask, time, spread_points}`
- `POSITION_LEVELS_PENDING` - SL/TP en cours `{request_id, ticket, symbol, sl, tp}` (drag graphique, applique optimiste cote UI)
- `POSITION_LEVELS_UPDATED` - SL/TP confirmes `{request_id, ticket, symbol, sl, tp, impact}`
- `POSITION_LEVELS_REJECTED` - SL/TP rejetes `{request_id, ticket, symbol, error_code, message, rollback_to}` : le frontend restaure `rollback_to` automatiquement
- `position_levels_pending` - SL/TP modification pending `{request_id, ticket, symbol, sl, tp}`
- `position_levels_updated` - SL/TP updated `{request_id, ticket, symbol, sl, tp, impact}`
- `position_levels_rejected` - SL/TP rejected `{request_id, ticket, symbol, error_code, message, rollback_to}`
- `equity_curve` - Equity curve array `[float, ...]`

## Schemas (Pydantic v2)

### AccountSnapshot
```python
login: int | None
server: str | None
account_mode: AccountMode  # DEMO | REAL_CENT | REAL_STANDARD
currency: str = "USC"
cent_scale: float = 100.0
balance_raw: float
balance_standard: float
equity_raw: float
equity_standard: float
margin_free_raw: float
floating_pnl_raw: float
floating_pnl_standard: float
daily_pnl_raw: float
daily_pnl_standard: float
daily_drawdown_pct: float
max_drawdown_pct: float
```

### SystemHealth
```python
mt5_connected: bool
algo_trading_enabled: bool
bot_state: BotState  # RUNNING | PAUSED | KILL_SWITCH_ACTIVE | DEGRADED
execution_mode: ExecutionMode  # OBSERVATION | PAPER | LIVE_MT5
ping_ms: int
tick_lag_ms: int
active_agents: List[str]
```

### PositionItem
```python
ticket: int
symbol: str
side: PositionSide  # BUY | SELL
volume_lots: float
open_price: float
current_price: float
sl: float
tp: float
profit_raw: float
profit_standard: float
ml_confidence: float
open_time: datetime | None
magic_number: int
```

### CandlePoint
```python
time: int  # Unix timestamp
open: float
high: float
low: float
close: float
volume: float
```

### SignalMarker
```python
time: int
signal: SignalType  # BUY | SELL | NONE
confidence: float
regime: str
```

### LogEntry
```python
timestamp: datetime
level: LogLevel  # INFO | WARN | ERROR | RISK | TRADE
source: str
message: str
metadata: Dict[str, Any]
```

### BotConfigPayload
```python
symbol: str = "EURUSD"
symbol_suffix: str = "c"
timeframe: str = "M5"
risk_per_trade_pct: float = 0.5
max_daily_loss_pct: float = 2.0
max_drawdown_pct: float = 5.0
max_open_positions: int = 3
max_open_positions_auto: bool | None = None  # None = ne pas modifier (set_config) ; true = total = max_positions_per_symbol x symboles actifs ; GET /api/config renvoie le total effectif
max_positions_per_symbol: int = 1
max_total_lots: float = 0.10
max_margin_usage_pct: float = 30.0
max_spread_points: int = 300
real_cent_max_lot: float = 0.01
allow_min_lot_override: bool = False
stop_loss_points: int = 150
take_profit_points: float = 300
ml_confidence_threshold: float = 0.62
ml_model_path: str = "runtime/model.pkl"
allow_live_trading: bool = False
allow_real_cent_trading: bool = False
dry_run: bool = True
```

### ModifyLevelsRequest
```python
request_id: str
symbol: str
sl: float | None
tp: float | None
source: str  # CHART_DRAG | CHART_INPUT | POSITION_DRAWER
client_timestamp: str  # ISO8601
expected_version: int
```

### ImpactEstimate
```python
estimated_loss_raw: float
estimated_loss_standard: float
estimated_profit_raw: float
estimated_profit_standard: float
```

### ModifyLevelsResponse
```python
ok: bool
retcode: int | None
ticket: int
sl: float
tp: float
rollback_to: Dict[str, float] | None
impact: ImpactEstimate | None
message: str
error_code: str | None  # STOPS_LEVEL_VIOLATION, RISK_LIMIT_EXCEEDED, INVALID_PRICE_PRECISION, POSITION_CLOSED_OR_STALE, MT5_DISCONNECTED, POSITION_NOT_FOUND, INTERNAL_ERROR
```

## Frontend Stack

- **React 18** + **TypeScript** + **Vite**
- **Tailwind CSS** - Dark terminal theme
- **Zustand** - State management (subscribeWithSelector for perf)
- **lightweight-charts** - TradingView Canvas (60fps via requestAnimationFrame)
- **Lucide React** - Icons
- **date-fns** - Date formatting

## UI Components

### CommandBar (Top)
- MT5 connection status + ping/tick lag
- Account badge (REAL_CENT/DEMO/REAL_STANDARD)
- UTC clock
- Bot state badge (RUNNING/PAUSED/KILL_SWITCH_ACTIVE/DEGRADED)
- Execution mode (OBSERVATION/PAPER/LIVE_MT5)
- Start / Pause / Kill Switch (double-confirm) / Kill OFF

### KPI Bar (Dual Scale)
- Balance, Equity, Floating PnL, Daily PnL, Free Margin
- Raw (USC) + Standard (USD) display
- Drawdown gauge with color thresholds
- Max Drawdown, ML Confidence status

### ChartPanel (lightweight-charts)
- Symbol selector: EURUSDc, XAUUSDc, BTCUSDc
- Timeframe: M1, M5, M15, H1, H4, D1
- Live spread display
- Candlestick chart with ML signal markers (BUY/SELL circles) — filterable with tooltip (confidence, regime, spread, RiskManager decision)
- **Interactive position lines**: Entry (dashed), SL (dotted red), TP (dotted green) — **drag to modify with live impact preview (points, %, dual currency)**
- Equity / Balance / % Drawdown curve toggle with risk thresholds
- Fullscreen mode
- 60fps rendering via requestAnimationFrame batching

### PositionsPanel
- Live positions table with dual-scale PnL
- ML confidence per position
- Expandable rows for details
- Close button per position
- Close All button
- History tab (placeholder)

### ConfigPanel
- Symbol/Suffix/Timeframe + **Display Mode** (Cent+Standard / Cent Only / Standard Only)
- Risk parameters (per-trade, daily loss, drawdown, max positions, per-symbol, total lots, margin usage, spread, cent max lot, min lot override)
- Strategy: SL/TP points, ML threshold, model path
- Execution & Safety: Live/Cent trading toggles, Dry Run mode
- **Named Presets** (Conservative/Balanced/Aggressive Cent, Demo Standard) — save/load/delete persistent
- Locked in LIVE_MT5 mode
- Agent status grid (HealthWatchdog, RiskGuard, LogRetention, DocSync)

### LogsPanel
- Real-time streaming (newest top)
- Filter: ALL/TRADE/RISK/WARN/ERROR/INFO
- Search across message/source/metadata
- Auto-scroll toggle
- Expandable metadata
- Export filtered to CSV

### Keyboard Shortcuts (Global, disabled in input fields)
| Key | Action |
|-----|--------|
| `?` | Toggle help modal |
| `Space` | Pause / Resume bot |
| `1` / `2` / `3` / `4` | Timeframe M1 / M5 / M15 / H1 |
| `R` | Recenter / Auto-scale chart |
| `G` | Toggle Chart / Equity curve |
| `Alt + K` | Kill Switch modal (double confirm) |
| `Alt + 1-5` | Switch tabs (Dashboard/Chart/Positions/Config/Logs) |
| `Esc` | Close modals/panels |

## Configuration Persistence

- Runtime config saved to `config/runtime_config.json`
- Loaded on startup if exists
- Validated via Pydantic `BotConfigPayload`

## Running

```bash
# Backend only
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --reload

# Frontend dev
cd frontend && npm run dev

# Full stack (Windows PowerShell)
.\scripts\start_dashboard.ps1

# Full stack (manual)
# Terminal 1: python -m uvicorn src.api.app:app --reload
# Terminal 2: cd frontend && npm run dev
```

## URLs

- Frontend: http://localhost:5173
- Backend API: http://127.0.0.1:8000
- API Docs: http://127.0.0.1:8000/docs
- WebSocket: ws://127.0.0.1:8000/ws/telemetry

## Extending with Real Provider

```python
# src/api/provider.py
class RealExnessCentStream(TelemetryProvider):
    def __init__(self, mt5_bridge, risk_manager, event_bus):
        self.mt5 = mt5_bridge
        self.risk = risk_manager
        self.bus = event_bus
    
    async def start(self):
        # Subscribe to MT5 events, start tick/candle streams
        pass
    
    # Implement all abstract methods using real MT5 data
    ...

# In src/api/app.py lifespan:
# provider = RealExnessCentStream(mt5_bridge, risk_manager, event_bus)
# await provider.start()
```

## Performance Notes

- WebSocket messages batched via `orjson`
- Frontend: Zustand selectors prevent unnecessary re-renders
- Chart updates: `requestAnimationFrame` loop flushes pending updates
- Candle data: Max 500 points per symbol in memory
- Logs: Max 1000 entries circular buffer
- Signals: Max 100 per symbol

## Security

- CORS: Configure for production
- Auth: Add JWT/OAuth for production deployment
- Kill switch: Double confirmation UI + server-side validation
- Config validation: Pydantic v2 strict mode