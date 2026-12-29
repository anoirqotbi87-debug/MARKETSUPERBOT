import type { LogEntry, LogLevel } from '@/types/telemetry';

export interface SymbolSpec {
  digits: number;
  point: number;
  contract: number;
}

const SPECS: Array<{ match: string; spec: SymbolSpec }> = [
  { match: 'XAU', spec: { digits: 3, point: 0.001, contract: 100 } },
  { match: 'XAG', spec: { digits: 3, point: 0.001, contract: 5000 } },
  { match: 'BTC', spec: { digits: 2, point: 0.01, contract: 1 } },
  { match: 'ETH', spec: { digits: 2, point: 0.01, contract: 1 } },
  { match: 'US30', spec: { digits: 1, point: 0.1, contract: 1 } },
  { match: 'NAS', spec: { digits: 1, point: 0.1, contract: 1 } },
  { match: 'SPX', spec: { digits: 1, point: 0.1, contract: 1 } },
  { match: 'JPY', spec: { digits: 3, point: 0.001, contract: 100000 } },
];

export function specFor(symbol: string): SymbolSpec {
  const s = (symbol || '').toUpperCase();
  const found = SPECS.find((entry) => s.includes(entry.match));
  if (found) return found.spec;
  if (s.includes('USD') || /^[A-Z]{6}/.test(s)) return { digits: 5, point: 0.00001, contract: 100000 };
  return { digits: 2, point: 0.01, contract: 1 };
}

export function formatPrice(price: number | null | undefined, symbol: string): string {
  if (price === null || price === undefined || !Number.isFinite(price)) return '—';
  const spec = specFor(symbol);
  return price.toFixed(spec.digits);
}

export function formatNumber(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return value.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function formatSigned(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toFixed(digits)}`;
}

export function formatPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return `${value.toFixed(digits)}%`;
}

export function utcClock(date: Date): string {
  const hh = String(date.getUTCHours()).padStart(2, '0');
  const mm = String(date.getUTCMinutes()).padStart(2, '0');
  const ss = String(date.getUTCSeconds()).padStart(2, '0');
  return `${hh}:${mm}:${ss}`;
}

export function formatUtcTime(value: string | number | Date, withMs = false): string {
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return '—';
  const base = utcClock(d);
  if (!withMs) return base;
  const ms = String(d.getUTCMilliseconds()).padStart(3, '0');
  return `${base}.${ms}`;
}

export function formatUtcDateTime(value: string | number | Date): string {
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return '—';
  const y = d.getUTCFullYear();
  const mo = String(d.getUTCMonth() + 1).padStart(2, '0');
  const da = String(d.getUTCDate()).padStart(2, '0');
  return `${y}-${mo}-${da} ${utcClock(d)} UTC`;
}

export function formatDuration(openTime: string | null): string {
  if (!openTime) return '—';
  const start = new Date(openTime).getTime();
  if (!Number.isFinite(start)) return '—';
  const diffSec = Math.max(0, Math.floor((Date.now() - start) / 1000));
  if (diffSec < 60) return `${diffSec}s`;
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ${mins % 60}m`;
  const days = Math.floor(hours / 24);
  return `${days}d ${hours % 24}h`;
}

export function formatLag(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)} s`;
  if (ms < 3600000) return `${(ms / 60000).toFixed(1)} min`;
  return `${(ms / 3600000).toFixed(1)} h`;
}

export function cn(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ');
}

export const LEVEL_STYLES: Record<LogLevel, { text: string; bg: string; border: string; label: string }> = {
  INFO: { text: 'text-sky-400', bg: 'bg-sky-400/10', border: 'border-sky-400/20', label: 'INFO' },
  WARN: { text: 'text-warn', bg: 'bg-warn/10', border: 'border-warn/25', label: 'WARN' },
  ERROR: { text: 'text-bad', bg: 'bg-bad/10', border: 'border-bad/25', label: 'ERROR' },
  RISK: { text: 'text-orange-400', bg: 'bg-orange-400/10', border: 'border-orange-400/25', label: 'RISK' },
  TRADE: { text: 'text-ok', bg: 'bg-ok/10', border: 'border-ok/25', label: 'TRADE' },
};

export const UTC_LABEL = 'UTC';

/**
 * Clés React stables pour une liste de logs : le backend n'expose pas d'identifiant
 * unique, on combine donc contenu + rang d'occurrence (les doublons stricts restent distincts
 * sans que les clés des autres lignes changent quand un nouveau log arrive en tête).
 */
export function stableLogKeys(entries: LogEntry[]): string[] {
  const seen = new Map<string, number>();
  return entries.map((e) => {
    const base = `${e.timestamp}|${e.level}|${e.source}|${e.message}`;
    const occ = seen.get(base) ?? 0;
    seen.set(base, occ + 1);
    return `${base}#${occ}`;
  });
}
