const API_BASE = '/api';

async function request<T>(endpoint: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${endpoint}`, {
    headers: { 'Content-Type': 'application/json', ...options?.headers },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ message: res.statusText }));
    throw new Error(err.message || `HTTP ${res.status}`);
  }
  return res.json();
}

export const api = {
  getState: () => request<{
    account: any;
    health: any;
    positions: any[];
    candles: Record<string, any[]>;
    signals: Record<string, any[]>;
    equity_curve: number[];
  }>('/state'),

  getConfig: () => request<any>('/config'),
  setConfig: (config: any) => request<any>('/config', { method: 'POST', body: JSON.stringify(config) }),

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
};