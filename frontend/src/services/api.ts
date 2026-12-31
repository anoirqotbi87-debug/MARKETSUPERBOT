import type { AccountSnapshot, BotConfigPayload, HealthResponse, ModifyLevelsRequest, ModifyLevelsResponse, PositionItem, SignalMarker, CandlePoint, SystemHealth } from '@/types/telemetry';
import { getLang } from '@/lib/i18n';

const API_BASE = '/api';

export function getApiAccessToken(): string | null {
  const stored = sessionStorage.getItem('apiAccessToken');
  if (stored && stored.trim().length >= 32) return stored;
  if (stored) sessionStorage.removeItem('apiAccessToken');
  const entered = window.prompt(
    getLang() === 'en'
      ? 'Enter the API access token configured in .env'
      : "Saisissez le jeton d'accès API configuré dans .env"
  );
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

function describeErrorPayload(payload: unknown, status: number): string {
  if (typeof payload === 'string' && payload.trim()) return payload;
  if (Array.isArray(payload)) {
    const parts = payload
      .map((item) => (item && typeof item === 'object' ? (item as { msg?: string; message?: string }).msg ?? (item as { message?: string }).message : String(item)))
      .filter((v): v is string => Boolean(v && String(v).trim()));
    if (parts.length) return parts.join(' · ');
  }
  if (payload && typeof payload === 'object') {
    const obj = payload as { message?: unknown; detail?: unknown; error_code?: unknown; error?: unknown };
    if (typeof obj.message === 'string' && obj.message.trim()) return obj.message;
    if (obj.detail !== undefined && typeof obj.detail !== 'string') {
      const nested = describeErrorPayload(obj.detail, status);
      if (nested) return nested;
    }
    if (typeof obj.detail === 'string' && obj.detail.trim()) return obj.detail;
    if (typeof obj.error_code === 'string' && obj.error_code.trim()) return obj.error_code;
    if (typeof obj.error === 'string' && obj.error.trim()) return obj.error;
    try {
      const serialized = JSON.stringify(payload);
      if (serialized && serialized !== '{}') return serialized;
    } catch {
      // ignore
    }
  }
  return `HTTP ${status}`;
}

async function request<T>(endpoint: string, options?: RequestInit): Promise<T> {
  const send = async (token: string): Promise<Response> => {
    const headers = new Headers(options?.headers);
    headers.set('Content-Type', 'application/json');
    headers.set('Authorization', `Bearer ${token}`);
    return fetch(`${API_BASE}${endpoint}`, {
      ...options,
      headers,
    });
  };

  let token = getApiAccessToken();
  if (!token) throw new Error('API access token is required');
  let res = await send(token);

  if (res.status === 401) {
    // Le jeton de session a peut-etre expire (redemarrage backend) : on tente
    // une reprise locale silencieuse avant d'afficher l'erreur.
    clearApiAccessToken();
    await bootstrapApiAccessToken();
    const refreshed = sessionStorage.getItem('apiAccessToken');
    if (refreshed && refreshed.trim().length >= 32 && refreshed !== token) {
      token = refreshed;
      res = await send(token);
    }
  }

  if (!res.ok) {
    const payload = await res.json().catch(() => null);
    if (res.status === 401) clearApiAccessToken();
    throw new Error(describeErrorPayload(payload, res.status));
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
  resetRisk: (deactivateKill = true) =>
    request<{
      ok: boolean;
      kill_switch: boolean;
      anchors?: { date: string; day_start_equity: number; peak_equity: number; kill_switch: boolean };
    }>('/control/reset-risk', {
      method: 'POST',
      body: JSON.stringify({ deactivate_kill: deactivateKill }),
    }),
  resetConsecutiveLosses: () =>
    request<{
      ok: boolean;
      bot_consecutive_losses: number;
      bot_loss_gate: boolean;
      bot_consec_reset_ts: number;
      kill_switch: boolean;
    }>('/control/reset-consecutive-losses', { method: 'POST' }),
  closePosition: (ticket: number) =>
    request<{ ok: boolean }>(`/positions/${ticket}/close`, { method: 'POST' }),
  closeAllPositions: () => request<{ ok: boolean }>('/positions/close-all', { method: 'POST' }),
  modifyPositionLevels: (ticket: number, req: Omit<ModifyLevelsRequest, 'ticket'>) =>
    request<ModifyLevelsResponse>(`/positions/${ticket}/levels`, {
      method: 'POST',
      body: JSON.stringify({ ...req, ticket }),
    }),
};
