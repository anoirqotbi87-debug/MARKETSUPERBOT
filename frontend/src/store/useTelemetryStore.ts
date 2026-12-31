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
  Timeframe,
  ChartType,
  LogFilter,
  ViewId,
  PositionLevelsPending,
  PositionLevelsUpdated,
  PositionLevelsRejected,
  ScanRecord,
  ScanStats,
  ScannerSnapshot,
} from '@/types/telemetry';

interface TelemetryState {
  wsConnected: boolean;
  wsConnecting: boolean;
  wsError: string | null;
  account: AccountSnapshot | null;
  health: SystemHealth | null;
  positions: PositionItem[];
  candles: Map<string, CandlePoint[]>;
  signals: Map<string, SignalMarker[]>;
  equityCurve: number[];
  logs: LogEntry[];
  config: BotConfigPayload | null;
  scanRecords: ScanRecord[];
  scanStats: ScanStats | null;
  activeView: ViewId;
  rightPanelOpen: boolean;
  selectedSymbol: string;
  selectedTimeframe: Timeframe;
  logFilter: LogFilter;
  logSearch: string;
  logAutoScroll: boolean;
  chartType: ChartType;
  ticks: Map<string, { bid: number; ask: number; time: number; spread_points: number }>;
  pendingLevels: Record<number, { request_id: string; prev_sl: number; prev_tp: number; sl: number; tp: number }>;
  lastLevelsError: string | null;
  showMlMarkers: boolean;
  showVolume: boolean;

  setWsConnected: (connected: boolean) => void;
  setWsConnecting: (connecting: boolean) => void;
  setWsError: (error: string | null) => void;
  handleMessage: (msg: TelemetryMessage) => void;
  setAccount: (account: AccountSnapshot) => void;
  setHealth: (health: SystemHealth) => void;
  setPositions: (positions: PositionItem[]) => void;
  setCandles: (symbol: string, candles: CandlePoint[]) => void;
  setSignals: (symbol: string, signals: SignalMarker[]) => void;
  setEquityCurve: (curve: number[]) => void;
  setLogs: (logs: LogEntry[]) => void;
  addLog: (log: LogEntry) => void;
  setConfig: (config: BotConfigPayload) => void;
  setActiveView: (view: ViewId) => void;
  toggleRightPanel: () => void;
  setRightPanelOpen: (open: boolean) => void;
  setSelectedSymbol: (symbol: string) => void;
  setSelectedTimeframe: (tf: Timeframe) => void;
  setLogFilter: (filter: LogFilter) => void;
  setLogSearch: (search: string) => void;
  setLogAutoScroll: (auto: boolean) => void;
  setChartType: (type: ChartType) => void;
  clearLogs: () => void;
  beginLevelsOptimistic: (ticket: number, requestId: string, sl: number, tp: number) => void;
  rollbackLevels: (ticket: number, sl: number, tp: number, error?: string) => void;
  setShowMlMarkers: (show: boolean) => void;
  setShowVolume: (show: boolean) => void;
}

const MAX_LOGS = 1500;
const MAX_SCAN_RECORDS = 600;

function isDuplicateLog(existing: LogEntry[], entry: LogEntry): boolean {
  const head = existing.length > 80 ? existing.slice(0, 80) : existing;
  return head.some(
    (l) => l.timestamp === entry.timestamp && l.message === entry.message && l.source === entry.source
  );
}

function applyPendingLevels(
  positions: PositionItem[],
  pending: TelemetryState['pendingLevels']
): PositionItem[] {
  if (!pending || Object.keys(pending).length === 0) return positions;
  return positions.map((p) => {
    const pend = pending[p.ticket];
    return pend ? { ...p, sl: pend.sl, tp: pend.tp } : p;
  });
}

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
    config: null,
    scanRecords: [],
    scanStats: null,
    activeView: 'cockpit',
    rightPanelOpen: true,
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
    showVolume: true,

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
          set((state) => {
            const cfgSymbols = data.config?.symbols ?? [];
            const posSymbols = (data.positions || []).map((p) => p.symbol);
            const known = new Set<string>([...cfgSymbols, ...posSymbols]);
            let selectedSymbol = state.selectedSymbol;
            if (!known.has(selectedSymbol)) {
              // Symbole par defaut ('EURUSDc') inconnu du broker reel : on bascule sur un symbole valide.
              const withData = cfgSymbols.find((s) => (state.candles.get(s)?.length ?? 0) > 0);
              selectedSymbol = withData || posSymbols[0] || cfgSymbols[0] || selectedSymbol;
            }
            return {
              account: data.account,
              health: data.health,
              positions: applyPendingLevels(data.positions, state.pendingLevels),
              config: data.config,
              selectedSymbol,
            };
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
          set((state) => ({ positions: applyPendingLevels(payload as PositionItem[], state.pendingLevels) }));
          break;
        }
        case 'candle': {
          const data = payload as { symbol: string } & CandlePoint;
          const { symbol, ...candle } = data;
          set((state) => {
            const newCandles = new Map(state.candles);
            const existing = newCandles.get(symbol) || [];
            const byTime = new Map(existing.map((c) => [c.time, c]));
            byTime.set(candle.time, candle);
            const updated = Array.from(byTime.values()).sort((a, b) => a.time - b.time).slice(-500);
            newCandles.set(symbol, updated);
            let selectedSymbol = state.selectedSymbol;
            if (existing.length === 0) {
              const currentLen = newCandles.get(selectedSymbol)?.length ?? 0;
              const isPositionSymbol = state.positions.some((p) => p.symbol === selectedSymbol);
              if (currentLen === 0 && !isPositionSymbol) selectedSymbol = symbol;
            }
            return { candles: newCandles, selectedSymbol };
          });
          break;
        }
        case 'candles': {
          const data = payload as { symbol: string; candles: CandlePoint[] };
          const incoming = data.candles || [];
          set((state) => {
            const newCandles = new Map(state.candles);
            const hasExisting = (state.candles.get(data.symbol)?.length ?? 0) > 0;
            if (incoming.length > 0 || hasExisting) {
              const byTime = new Map(incoming.map((c) => [c.time, c]));
              newCandles.set(data.symbol, Array.from(byTime.values()).sort((a, b) => a.time - b.time).slice(-500));
            }
            let selectedSymbol = state.selectedSymbol;
            if (incoming.length > 0 && !hasExisting) {
              const currentLen = state.candles.get(selectedSymbol)?.length ?? 0;
              const isPositionSymbol = state.positions.some((p) => p.symbol === selectedSymbol);
              if (currentLen === 0 && !isPositionSymbol) selectedSymbol = data.symbol;
            }
            return { candles: newCandles, selectedSymbol };
          });
          break;
        }
        case 'signal': {
          const data = payload as { symbol: string } & SignalMarker;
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
          const data = payload as { symbol: string; signals: SignalMarker[] };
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
          const entry = payload as LogEntry;
          set((state) => {
            if (isDuplicateLog(state.logs, entry)) return state;
            return { logs: [entry, ...state.logs].slice(0, MAX_LOGS) };
          });
          break;
        }
        case 'config': {
          set({ config: payload as BotConfigPayload });
          break;
        }
        case 'scanner': {
          const data = payload as ScannerSnapshot;
          const records = [...(data?.records || [])].sort((a, b) => b.ts - a.ts).slice(0, MAX_SCAN_RECORDS);
          set({ scanRecords: records, scanStats: data?.stats || null });
          break;
        }
        case 'scan': {
          const data = payload as { records: ScanRecord[]; stats: ScanStats };
          if (data?.stats) {
            const incoming = data.records || [];
            set((state) => {
              const seen = new Set(state.scanRecords.map((r) => r.id));
              const fresh = incoming.filter((r) => !seen.has(r.id));
              const merged = [...fresh, ...state.scanRecords].sort((a, b) => b.ts - a.ts).slice(0, MAX_SCAN_RECORDS);
              return { scanRecords: merged, scanStats: data.stats };
            });
          }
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
    addLog: (log) =>
      set((state) => {
        if (isDuplicateLog(state.logs, log)) return state;
        return { logs: [log, ...state.logs].slice(0, MAX_LOGS) };
      }),
    setConfig: (config) => set({ config }),
    setActiveView: (view) => set({ activeView: view }),
    toggleRightPanel: () => set((state) => ({ rightPanelOpen: !state.rightPanelOpen })),
    setRightPanelOpen: (open) => set({ rightPanelOpen: open }),
    setSelectedSymbol: (symbol) => set({ selectedSymbol: symbol }),
    setSelectedTimeframe: (tf) => set({ selectedTimeframe: tf }),
    setLogFilter: (filter) => set({ logFilter: filter }),
    setLogSearch: (search) => set({ logSearch: search }),
    setLogAutoScroll: (auto) => set({ logAutoScroll: auto }),
    setChartType: (type) => set({ chartType: type }),
    clearLogs: () => set({ logs: [] }),
    setShowMlMarkers: (show) => set({ showMlMarkers: show }),
    setShowVolume: (show) => set({ showVolume: show }),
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
