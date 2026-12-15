import type { AccountSnapshot, BotConfigPayload, HealthResponse, ModifyLevelsRequest, ModifyLevelsResponse, PositionItem, SignalMarker, CandlePoint, SystemHealth } from '@/types/telemetry';

const API_BASE = '/api';

async function request<T>(endpoint: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${endpoint}`, {
    headers: { 'Content-Type': 'application/json', ...options?.headers },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ message: res.statusText }));
    throw new Error(err.message || (err as { detail?: string }).detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export interface StateResponse {
  account: AccountSnapshot;
  health: SystemHealth;
  positions: PositionItem[];
  candles: Record<string, CandlePoint[]>;
  signals: Record<string, SignalMarker[]>;
  equity_curve: number[];
}

export const api = {
  getHealth: async () => {
    const res = await fetch('/api/health');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json() as Promise<HealthResponse>;
  },
  getState: () => request<StateResponse>('/state'),
  getConfig: () => request<BotConfigPayload>('/config'),
  setConfig: (config: BotConfigPayload) => request<BotConfigPayload>('/config', { method: 'POST', body: JSON.stringify(config) }),
  controlStart: () => request<{ ok: boolean }>('/control/start', { method: 'POST' }),
  controlPause: () => request<{ ok: boolean }>('/control/pause', { method: 'POST' }),
  controlKillSwitch: (activate: boolean) =>
    request<{ ok: boolean; kill_switch: boolean }>('/control/kill-switch', {
      method: 'POST',
      body: JSON.stringify({ activate }),
    }),
  closePosition: (ticket: number) =>
    request<{ ok: boolean }>(`/positions/${ticket}/close`, { method: 'POST' }),
  closeAllPositions: () => request<{ ok: boolean }>('/positions/close-all', { method: 'POST' }),
  modifyPositionLevels: (ticket: number, req: Omit<ModifyLevelsRequest, 'ticket'>) =>
    request<ModifyLevelsResponse>(`/positions/${ticket}/levels`, {
      method: 'POST',
      body: JSON.stringify({ ...req, ticket }),
    }),
};
