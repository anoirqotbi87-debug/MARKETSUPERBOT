export type AccountMode = 'DEMO' | 'REAL_CENT' | 'REAL_STANDARD' | 'UNKNOWN';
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
  margin_used_raw: number;
  margin_used_standard: number;
  margin_usage_pct: number;
  floating_pnl_raw: number;
  floating_pnl_standard: number;
  day_start_equity_raw?: number;
  peak_equity_raw?: number;
  daily_pnl_raw: number;
  daily_pnl_standard: number;
  daily_drawdown_pct: number;
  max_drawdown_pct: number;
  // Garde-fou bot (scope magic_number) + niveau de marge compte (lecture seule).
  bot_guard_enabled?: boolean;
  bot_pnl_today_raw?: number;
  bot_pnl_today_standard?: number;
  bot_daily_loss_pct?: number;
  bot_drawdown_pct?: number;
  bot_consecutive_losses?: number;
  account_margin_level_pct?: number | null;
}

export interface SystemHealth {
  mt5_connected: boolean;
  algo_trading_enabled: boolean;
  bot_state: BotState;
  execution_mode: ExecutionMode;
  kill_switch?: boolean;
  kill_reason?: string | null;
  dry_run?: boolean;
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

export interface SlTpCalibrationEntry {
  sl_points: number;
  tp_points: number;
  representative_symbol: string;
}

export interface BotConfigPayload {
  symbol: string;
  symbol_suffix: string;
  symbols?: string[];
  signal_engine_mode?: string;
  timeframe: string;
  magic_number?: number;
  risk_per_trade_pct: number;
  max_daily_loss_pct: number;
  max_drawdown_pct: number;
  max_open_positions: number;
  max_open_positions_auto?: boolean;
  max_positions_per_symbol: number;
  max_total_lots: number;
  max_margin_usage_pct: number;
  max_spread_points: number;
  max_spread_points_metals?: number | null;
  max_spread_points_crypto?: number | null;
  real_cent_max_lot: number;
  allow_min_lot_override: boolean;
  stop_loss_points: number;
  take_profit_points: number;
  sl_tp_profile: string;
  metals_stop_loss_points?: number | null;
  metals_take_profit_points?: number | null;
  crypto_stop_loss_points?: number | null;
  crypto_take_profit_points?: number | null;
  calibration?: Record<string, SlTpCalibrationEntry> | null;
  ml_confidence_threshold: number;
  ml_model_path: string;
  allow_live_trading: boolean;
  allow_real_cent_trading: boolean;
  dry_run: boolean;
  // Garde-fou a deux niveaux (pilote par le .env, lecture seule via l'API).
  risk_bot_guard_enabled?: boolean;
  risk_bot_max_daily_loss_pct?: number;
  risk_bot_max_drawdown_pct?: number;
  risk_bot_max_consecutive_losses?: number;
  account_kill_margin_level_pct?: number;
  account_kill_equity_drop_pct?: number;
}

export interface ImpactEstimate {
  estimated_loss_raw: number;
  estimated_loss_standard: number;
  estimated_profit_raw: number;
  estimated_profit_standard: number;
}

export interface ModifyLevelsRequest {
  ticket: number;
  request_id: string;
  symbol: string;
  sl: number | null;
  tp: number | null;
  source: 'CHART_DRAG' | 'CHART_INPUT' | 'POSITION_DRAWER';
  client_timestamp: string;
  expected_version: number;
}

export interface ModifyLevelsResponse {
  ok: boolean;
  retcode: number | null;
  ticket: number;
  sl: number;
  tp: number;
  rollback_to: { sl: number; tp: number } | null;
  impact: ImpactEstimate | null;
  message: string;
  error_code: string | null;
}

export interface PositionLevelsPending {
  topic: 'POSITION_LEVELS_PENDING' | 'position_levels_pending';
  request_id: string;
  ticket: number;
  symbol: string;
  sl: number | null;
  tp: number | null;
}

export interface PositionLevelsUpdated {
  topic: 'POSITION_LEVELS_UPDATED' | 'position_levels_updated';
  request_id: string;
  ticket: number;
  symbol: string;
  sl: number;
  tp: number;
  impact: ImpactEstimate | null;
}

export interface PositionLevelsRejected {
  topic: 'POSITION_LEVELS_REJECTED' | 'position_levels_rejected';
  request_id: string;
  ticket: number;
  symbol: string;
  error_code: string;
  message: string;
  rollback_to: { sl: number; tp: number };
}

export interface TelemetryMessage {
  topic: string;
  payload: unknown;
  timestamp: string;
}

export type ScanStatus = 'executed' | 'rejected' | 'blocked' | 'failed';

export interface ScanRecord {
  id: number;
  ts: number;
  symbol: string;
  side: 'BUY' | 'SELL' | null;
  status: ScanStatus;
  reason_code: string;
  detail: string;
  confidence: number;
  proba: number;
  direction_proba: number | null;
  threshold: number;
  spread_points: number;
  ticket: number | null;
  volume: number | null;
  price: number | null;
}

export interface ScanSymbolStat {
  scanned: number;
  executed: number;
  rejected: number;
  blocked: number;
  failed: number;
  last_status: ScanStatus | null;
  last_reason: string | null;
  last_ts: number | null;
}

export interface ScanStats {
  scanned: number;
  executed: number;
  rejected: number;
  blocked: number;
  failed: number;
  signals: number;
  by_reason: Record<string, number>;
  by_symbol: Record<string, ScanSymbolStat>;
  last_execution: ScanRecord | null;
  last_record_ts: number | null;
  since: number;
}

export interface ScannerSnapshot {
  records: ScanRecord[];
  stats: ScanStats;
  max_seq?: number;
}

export interface HealthResponse {
  ok: boolean;
  running: boolean;
  kill_switch: boolean;
  dry_run: boolean;
  paused?: boolean;
  bot_state?: string | null;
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

export const DEFAULT_SYMBOLS = ['EURUSDc', 'GBPUSDc', 'XAUUSDc', 'BTCUSDc', 'US30c'] as const;
export const SYMBOLS = DEFAULT_SYMBOLS;
export type Symbol = string;

export const TIMEFRAMES: Timeframe[] = ['M1', 'M5', 'M15', 'H1', 'H4', 'D1'];

export type LogFilter = 'ALL' | 'INFO' | 'WARN' | 'ERROR' | 'RISK' | 'TRADE';
export type ViewId = 'cockpit' | 'positions' | 'execution' | 'risk' | 'logs';
export type ChartType = 'candles' | 'equity';