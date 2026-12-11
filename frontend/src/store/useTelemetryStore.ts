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
  logFilter: 'ALL' | 'TRADE' | 'RISK' | 'WARN' | 'ERROR';
  logSearch: string;
  logAutoScroll: boolean;
  chartType: 'candles' | 'equity';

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
  setLogFilter: (filter: 'ALL' | 'TRADE' | 'RISK' | 'WARN' | 'ERROR') => void;
  setLogSearch: (search: string) => void;
  setLogAutoScroll: (auto: boolean) => void;
  setChartType: (type: 'candles' | 'equity') => void;
  clearLogs: () => void;
}

const initialConfig: BotConfigPayload = {
  symbol: 'EURUSDc',
  symbol_suffix: 'c',
  timeframe: 'M5',
  risk_per_trade_pct: 0.5,
  max_daily_loss_pct: 2.0,
  max_drawdown_pct: 5.0,
  max_open_positions: 3,
  max_spread_points: 300,
  real_cent_max_lot: 0.01,
  ml_confidence_threshold: 0.62,
  allow_live_trading: false,
  allow_real_cent_trading: false,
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
            const updated = [...existing, candle].slice(-500);
            newCandles.set(symbol, updated);
            return { candles: newCandles };
          });
          break;
        }
        case 'candles': {
          const data = payload as { symbol: Symbol; candles: CandlePoint[] };
          set((state) => {
            const newCandles = new Map(state.candles);
            newCandles.set(data.symbol, data.candles);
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
  }))
);