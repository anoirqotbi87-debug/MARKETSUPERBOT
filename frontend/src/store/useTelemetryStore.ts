import { create } from 'zustand';
import { subscribeWithSelector } from 'zustand/middleware';
import type {
  AccountSnapshot,
  SystemHealth,
  PositionItem,
  CandlePoint,
  SignalMarker,
  LogEntry,
  BotConfigPayload,
  TelemetryMessage,
  Symbol,
  Timeframe,
  PositionLevelsPending,
  PositionLevelsUpdated,
  PositionLevelsRejected,
} from '@/types/telemetry';

interface TelemetryState {
  wsConnected: boolean;
  wsConnecting: boolean;
  wsError: string | null;
  account: AccountSnapshot | null;
  health: SystemHealth | null;
  positions: PositionItem[];
  candles: Map<Symbol, CandlePoint[]>;
  signals: Map<Symbol, SignalMarker[]>;
  equityCurve: number[];
  logs: LogEntry[];
  config: BotConfigPayload | null;
  selectedSymbol: Symbol;
  selectedTimeframe: Timeframe;
  logFilter: 'ALL' | 'TRADE' | 'RISK' | 'WARN' | 'ERROR' | 'INFO';
  logSearch: string;
  logAutoScroll: boolean;
  chartType: 'candles' | 'equity';
  ticks: Map<string, { bid: number; ask: number; time: number; spread_points: number }>;
  pendingLevels: Record<number, { request_id: string; prev_sl: number; prev_tp: number; sl: number; tp: number }>;
  lastLevelsError: string | null;
  showMlMarkers: boolean;

  setWsConnected: (connected: boolean) => void;
  setWsConnecting: (connecting: boolean) => void;
  setWsError: (error: string | null) => void;
  handleMessage: (msg: TelemetryMessage) => void;
  setAccount: (account: AccountSnapshot) => void;
  setHealth: (health: SystemHealth) => void;
  setPositions: (positions: PositionItem[]) => void;
  setCandles: (symbol: Symbol, candles: CandlePoint[]) => void;
  setSignals: (symbol: Symbol, signals: SignalMarker[]) => void;
  setEquityCurve: (curve: number[]) => void;
  setLogs: (logs: LogEntry[]) => void;
  addLog: (log: LogEntry) => void;
  setConfig: (config: BotConfigPayload) => void;
  setSelectedSymbol: (symbol: Symbol) => void;
  setSelectedTimeframe: (tf: Timeframe) => void;
  setLogFilter: (filter: 'ALL' | 'TRADE' | 'RISK' | 'WARN' | 'ERROR' | 'INFO') => void;
  setLogSearch: (search: string) => void;
  setLogAutoScroll: (auto: boolean) => void;
  setChartType: (type: 'candles' | 'equity') => void;
  clearLogs: () => void;
  beginLevelsOptimistic: (ticket: number, requestId: string, sl: number, tp: number) => void;
  rollbackLevels: (ticket: number, sl: number, tp: number, error?: string) => void;
  setShowMlMarkers: (show: boolean) => void;
}

const initialConfig: BotConfigPayload = {
  symbol: 'EURUSDc',
  symbol_suffix: 'c',
  timeframe: 'M5',
  risk_per_trade_pct: 0.5,
  max_daily_loss_pct: 2.0,
  max_drawdown_pct: 5.0,
  max_open_positions: 3,
  max_positions_per_symbol: 1,
  max_total_lots: 0.1,
  max_margin_usage_pct: 30,
  max_spread_points: 300,
  max_spread_points_metals: null,
  max_spread_points_crypto: null,
  real_cent_max_lot: 0.01,
  allow_min_lot_override: false,
  stop_loss_points: 150,
  take_profit_points: 300,
  sl_tp_profile: 'AUTO',
  metals_stop_loss_points: null,
  metals_take_profit_points: null,
  crypto_stop_loss_points: null,
  crypto_take_profit_points: null,
  calibration: null,
  ml_confidence_threshold: 0.62,
  ml_model_path: 'runtime/model.pkl',
  allow_live_trading: false,
  allow_real_cent_trading: false,
  dry_run: true,
};

export const useTelemetryStore = create<TelemetryState>()(
  subscribeWithSelector((set) => ({
    wsConnected: false,
    wsConnecting: false,
    wsError: null,
    account: null,
    health: null,
    positions: [],
    candles: new Map(),
    signals: new Map(),
    equityCurve: [],
    logs: [],
    config: initialConfig,
    selectedSymbol: 'EURUSDc',
    selectedTimeframe: 'M5',
    logFilter: 'ALL',
    logSearch: '',
    logAutoScroll: true,
    chartType: 'candles',
    ticks: new Map(),
    pendingLevels: {},
    lastLevelsError: null,
    showMlMarkers: true,

    setWsConnected: (connected) => set({ wsConnected: connected, wsConnecting: false, wsError: null }),
    setWsConnecting: (connecting) => set({ wsConnecting: connecting }),
    setWsError: (error) => set({ wsError: error, wsConnecting: false, wsConnected: false }),

    handleMessage: (msg) => {
      const { topic, payload } = msg;
      switch (topic) {
        case 'init': {
          const data = payload as {
            account: AccountSnapshot;
            health: SystemHealth;
            positions: PositionItem[];
            config: BotConfigPayload;
          };
          set({
            account: data.account,
            health: data.health,
            positions: data.positions,
            config: data.config,
          });
          break;
        }
        case 'account': {
          set({ account: payload as AccountSnapshot });
          break;
        }
        case 'health': {
          set({ health: payload as SystemHealth });
          break;
        }
        case 'positions': {
          set({ positions: payload as PositionItem[] });
          break;
        }
        case 'candle': {
          const data = payload as { symbol: Symbol } & CandlePoint;
          const { symbol, ...candle } = data;
          set((state) => {
            const newCandles = new Map(state.candles);
            const existing = newCandles.get(symbol) || [];
            const byTime = new Map(existing.map((c) => [c.time, c]));
            byTime.set(candle.time, candle);
            const updated = Array.from(byTime.values()).sort((a, b) => a.time - b.time).slice(-500);
            newCandles.set(symbol, updated);
            return { candles: newCandles };
          });
          break;
        }
        case 'candles': {
          const data = payload as { symbol: Symbol; candles: CandlePoint[] };
          set((state) => {
            const newCandles = new Map(state.candles);
            const byTime = new Map((data.candles || []).map((c) => [c.time, c]));
            newCandles.set(data.symbol, Array.from(byTime.values()).sort((a, b) => a.time - b.time).slice(-500));
            return { candles: newCandles };
          });
          break;
        }
        case 'signal': {
          const data = payload as { symbol: Symbol } & SignalMarker;
          const { symbol, ...signal } = data;
          set((state) => {
            const newSignals = new Map(state.signals);
            const existing = newSignals.get(symbol) || [];
            const updated = [...existing, signal].slice(-100);
            newSignals.set(symbol, updated);
            return { signals: newSignals };
          });
          break;
        }
        case 'signals': {
          const data = payload as { symbol: Symbol; signals: SignalMarker[] };
          set((state) => {
            const newSignals = new Map(state.signals);
            newSignals.set(data.symbol, data.signals);
            return { signals: newSignals };
          });
          break;
        }
        case 'equity_curve': {
          set({ equityCurve: payload as number[] });
          break;
        }
        case 'log': {
          const log = payload as LogEntry;
          set((state) => ({ logs: [log, ...state.logs].slice(0, 1000) }));
          break;
        }
        case 'config': {
          set({ config: payload as BotConfigPayload });
          break;
        }
        case 'tick': {
          const data = payload as { symbol: string; bid: number; ask: number; time: number; spread_points: number };
          if (data?.symbol) {
            set((state) => {
              const ticks = new Map(state.ticks);
              ticks.set(data.symbol, { bid: data.bid, ask: data.ask, time: data.time, spread_points: data.spread_points });
              return { ticks };
            });
          }
          break;
        }
        case 'POSITION_LEVELS_PENDING':
        case 'position_levels_pending': {
          const data = payload as PositionLevelsPending;
          set((state) => ({
            pendingLevels: {
              ...state.pendingLevels,
              [data.ticket]: {
                request_id: data.request_id,
                prev_sl: state.positions.find((p) => p.ticket === data.ticket)?.sl ?? 0,
                prev_tp: state.positions.find((p) => p.ticket === data.ticket)?.tp ?? 0,
                sl: data.sl ?? 0,
                tp: data.tp ?? 0,
              },
            },
          }));
          break;
        }
        case 'POSITION_LEVELS_UPDATED':
        case 'position_levels_updated': {
          const data = payload as PositionLevelsUpdated;
          set((state) => {
            const pendingLevels = { ...state.pendingLevels };
            delete pendingLevels[data.ticket];
            return {
              pendingLevels,
              lastLevelsError: null,
              positions: state.positions.map((p) => (p.ticket === data.ticket ? { ...p, sl: data.sl, tp: data.tp } : p)),
            };
          });
          break;
        }
        case 'POSITION_LEVELS_REJECTED':
        case 'position_levels_rejected': {
          const data = payload as PositionLevelsRejected;
          set((state) => {
            const pendingLevels = { ...state.pendingLevels };
            delete pendingLevels[data.ticket];
            return {
              pendingLevels,
              lastLevelsError: `${data.error_code}: ${data.message}`,
              positions: state.positions.map((p) =>
                p.ticket === data.ticket ? { ...p, sl: data.rollback_to.sl, tp: data.rollback_to.tp } : p
              ),
            };
          });
          break;
        }
        default:
          break;
      }
    },

    setAccount: (account) => set({ account }),
    setHealth: (health) => set({ health }),
    setPositions: (positions) => set({ positions }),
    setCandles: (symbol, candles) =>
      set((state) => {
        const newCandles = new Map(state.candles);
        newCandles.set(symbol, candles);
        return { candles: newCandles };
      }),
    setSignals: (symbol, signals) =>
      set((state) => {
        const newSignals = new Map(state.signals);
        newSignals.set(symbol, signals);
        return { signals: newSignals };
      }),
    setEquityCurve: (curve) => set({ equityCurve: curve }),
    setLogs: (logs) => set({ logs }),
    addLog: (log) => set((state) => ({ logs: [log, ...state.logs].slice(0, 1000) })),
    setConfig: (config) => set({ config }),
    setSelectedSymbol: (symbol) => set({ selectedSymbol: symbol }),
    setSelectedTimeframe: (tf) => set({ selectedTimeframe: tf }),
    setLogFilter: (filter) => set({ logFilter: filter }),
    setLogSearch: (search) => set({ logSearch: search }),
    setLogAutoScroll: (auto) => set({ logAutoScroll: auto }),
    setChartType: (type) => set({ chartType: type }),
    clearLogs: () => set({ logs: [] }),
    setShowMlMarkers: (show) => set({ showMlMarkers: show }),
    beginLevelsOptimistic: (ticket, requestId, sl, tp) =>
      set((state) => {
        const pos = state.positions.find((p) => p.ticket === ticket);
        if (!pos) return state;
        return {
          pendingLevels: { ...state.pendingLevels, [ticket]: { request_id: requestId, prev_sl: pos.sl ?? 0, prev_tp: pos.tp ?? 0, sl, tp } },
          positions: state.positions.map((p) => (p.ticket === ticket ? { ...p, sl, tp } : p)),
          lastLevelsError: null,
        };
      }),
    rollbackLevels: (ticket, sl, tp, error) =>
      set((state) => {
        const pendingLevels = { ...state.pendingLevels };
        delete pendingLevels[ticket];
        return {
          pendingLevels,
          lastLevelsError: error ?? state.lastLevelsError,
          positions: state.positions.map((p) => (p.ticket === ticket ? { ...p, sl, tp } : p)),
        };
      }),
  }))
);
