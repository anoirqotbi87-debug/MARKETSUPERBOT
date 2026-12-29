import type { AccountSnapshot, BotConfigPayload, HealthResponse, ModifyLevelsRequest, ModifyLevelsResponse, PositionItem, SignalMarker, CandlePoint, SystemHealth } from '@/types/telemetry';

const API_BASE = '/api';

export function getApiAccessToken(): string | null {
  const stored = sessionStorage.getItem('apiAccessToken');
  if (stored && stored.trim().length >= 32) return stored;
  if (stored) sessionStorage.removeItem('apiAccessToken');
  const entered = window.prompt('Enter the API access token configured in .env');
  const token = entered?.trim();
  if (!token) return null;
  sessionStorage.setItem('apiAccessToken', token);
  return token;
}

/**
 * Session locale automatique : le backend (boucle locale uniquement) fournit le jeton API
 * au dashboard servi sur 127.0.0.1/localhost. Evite toute saisie manuelle de cle API.
 * En cas d'echec (acces distant, jeton absent), getApiAccessToken() garde le prompt en secours.
 */
export async function bootstrapApiAccessToken(): Promise<void> {
  const stored = sessionStorage.getItem('apiAccessToken');
  if (stored && stored.trim().length >= 32) return;
  try {
    const res = await fetch('/api/local-session', {
      cache: 'no-store',
      credentials: 'same-origin',
      headers: { 'X-MSB-Client': 'dashboard' },
    });
    if (!res.ok) return;
    const data = (await res.json()) as { token?: unknown };
    const token = typeof data?.token === 'string' ? data.token.trim() : '';
    if (token.length < 32) return;
    sessionStorage.setItem('apiAccessToken', token);
  } catch {
    // Le prompt manuel reste disponible si le bootstrap local echoue.
  }
}

export function clearApiAccessToken(): void {
  sessionStorage.removeItem('apiAccessToken');
}

async function request<T>(endpoint: string, options?: RequestInit): Promise<T> {
  const token = getApiAccessToken();
  if (!token) throw new Error('API access token is required');
  const headers = new Headers(options?.headers);
  headers.set('Content-Type', 'application/json');
  headers.set('Authorization', `Bearer ${token}`);
  const res = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ message: res.statusText }));
    if (res.status === 401) sessionStorage.removeItem('apiAccessToken');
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
