export type AccountMode = 'DEMO' | 'REAL_CENT' | 'REAL_STANDARD';
export type BotState = 'RUNNING' | 'PAUSED' | 'KILL_SWITCH_ACTIVE' | 'DEGRADED';
export type ExecutionMode = 'OBSERVATION' | 'PAPER' | 'LIVE_MT5';
export type PositionSide = 'BUY' | 'SELL';
export type SignalType = 'BUY' | 'SELL' | 'NONE';
export type LogLevel = 'INFO' | 'WARN' | 'ERROR' | 'RISK' | 'TRADE';

export interface DualAmount {
  raw: number;
  currency_raw: string;
  standard: number;
  currency_standard: string;
  cent_scale: number;
  is_cent: boolean;
  label: string;
}

export interface AccountSnapshot {
  login: number | null;
  server: string | null;
  account_mode: AccountMode;
  currency: string;
  cent_scale: number;
  balance_raw: number;
  balance_standard: number;
  equity_raw: number;
  equity_standard: number;
  margin_free_raw: number;
  floating_pnl_raw: number;
  floating_pnl_standard: number;
  daily_pnl_raw: number;
  daily_pnl_standard: number;
  daily_drawdown_pct: number;
  max_drawdown_pct: number;
}

export interface SystemHealth {
  mt5_connected: boolean;
  algo_trading_enabled: boolean;
  bot_state: BotState;
  execution_mode: ExecutionMode;
  ping_ms: number;
  tick_lag_ms: number;
  active_agents: string[];
}

export interface PositionItem {
  ticket: number;
  symbol: string;
  side: PositionSide;
  volume_lots: number;
  open_price: number;
  current_price: number;
  sl: number;
  tp: number;
  profit_raw: number;
  profit_standard: number;
  ml_confidence: number;
  open_time: string | null;
  magic_number: number;
}

export interface CandlePoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface SignalMarker {
  time: number;
  signal: SignalType;
  confidence: number;
  regime: string;
}

export interface LogEntry {
  timestamp: string;
  level: LogLevel;
  source: string;
  message: string;
  metadata: Record<string, unknown>;
}

export interface BotConfigPayload {
  symbol: string;
  symbol_suffix: string;
  timeframe: string;
  risk_per_trade_pct: number;
  max_daily_loss_pct: number;
  max_drawdown_pct: number;
  max_open_positions: number;
  max_spread_points: number;
  real_cent_max_lot: number;
  ml_confidence_threshold: number;
  allow_live_trading: boolean;
  allow_real_cent_trading: boolean;
}

export interface TelemetryMessage {
  topic: string;
  payload: unknown;
  timestamp: string;
}

export interface HealthResponse {
  ok: boolean;
  running: boolean;
  kill_switch: boolean;
  dry_run: boolean;
}

export interface TradeResponse {
  ok: boolean;
  retcode: number | null;
  ticket: number | null;
  volume: number;
  price: number;
  message: string;
  dry_run: boolean;
}

export type Timeframe = 'M1' | 'M5' | 'M15' | 'H1' | 'H4' | 'D1';

export const SYMBOLS = ['EURUSDc', 'XAUUSDc', 'BTCUSDc'] as const;
export type Symbol = typeof SYMBOLS[number];

export const TIMEFRAMES: Timeframe[] = ['M1', 'M5', 'M15', 'H1', 'H4', 'D1'];