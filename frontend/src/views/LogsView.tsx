import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDownToLine,
  Download,
  FileJson,
  FileText,
  Pause,
  Play,
  Search,
  Terminal,
  Trash2,
} from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import type { LogEntry, LogFilter } from '@/types/telemetry';
import { LEVEL_STYLES, cn, formatUtcTime, stableLogKeys } from '@/lib/format';
import { tf, tr } from '@/lib/i18n';

const FILTERS: Array<{ id: LogFilter; label: string }> = [
  { id: 'ALL', label: 'Tous' },
  { id: 'INFO', label: 'INFO' },
  { id: 'WARN', label: 'WARN' },
  { id: 'ERROR', label: 'ERROR' },
  { id: 'RISK', label: 'RISK' },
  { id: 'TRADE', label: 'TRADE' },
];

function matchesSearch(entry: LogEntry, query: string): boolean {
  if (!query) return true;
  const q = query.toLowerCase();
  if (entry.message.toLowerCase().includes(q)) return true;
  if (entry.source.toLowerCase().includes(q)) return true;
  if (entry.level.toLowerCase().includes(q)) return true;
  if (entry.metadata && Object.keys(entry.metadata).length > 0) {
    try {
      if (JSON.stringify(entry.metadata).toLowerCase().includes(q)) return true;
    } catch {
      // ignore
    }
  }
  return false;
}

function downloadFile(name: string, content: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function LogsView() {
  const logs = useTelemetryStore((s) => s.logs);
  const logFilter = useTelemetryStore((s) => s.logFilter);
  const logSearch = useTelemetryStore((s) => s.logSearch);
  const logAutoScroll = useTelemetryStore((s) => s.logAutoScroll);
  const setLogFilter = useTelemetryStore((s) => s.setLogFilter);
  const setLogSearch = useTelemetryStore((s) => s.setLogSearch);
  const setLogAutoScroll = useTelemetryStore((s) => s.setLogAutoScroll);
  const clearLogs = useTelemetryStore((s) => s.clearLogs);

  const [paused, setPaused] = useState(false);
  const [frozen, setFrozen] = useState<LogEntry[] | null>(null);
  const [nowTick, setNowTick] = useState(0);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const id = window.setInterval(() => setNowTick((v) => v + 1), 30000);
    return () => window.clearInterval(id);
  }, []);

  const source = paused && frozen ? frozen : logs;

  const counts = useMemo(() => {
    const c: Record<string, number> = { ALL: source.length };
    source.forEach((l) => {
      c[l.level] = (c[l.level] ?? 0) + 1;
    });
    return c;
  }, [source]);

  const filtered = useMemo(() => {
    const q = logSearch.trim();
    return source.filter((l) => {
      if (logFilter !== 'ALL' && l.level !== logFilter) return false;
      return matchesSearch(l, q);
    });
  }, [source, logFilter, logSearch]);

  const chronological = useMemo(() => [...filtered].reverse(), [filtered]);
  const rowKeys = useMemo(() => stableLogKeys(chronological), [chronological]);

  useEffect(() => {
    if (paused || !logAutoScroll || !scrollRef.current) return;
    const el = scrollRef.current;
    el.scrollTop = el.scrollHeight;
  }, [chronological.length, paused, logAutoScroll]);

  const togglePause = () => {
    if (paused) {
      setPaused(false);
      setFrozen(null);
    } else {
      setFrozen(logs);
      setPaused(true);
    }
  };

  const handleClear = () => {
    clearLogs();
    if (paused) setFrozen([]);
  };

  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z');

  const exportJson = () => {
    downloadFile(`marketsuperbot-logs-${stamp}.json`, JSON.stringify(filtered, null, 2), 'application/json');
  };

  const exportTxt = () => {
    const lines = chronological.map((l) => {
      const meta = l.metadata && Object.keys(l.metadata).length > 0 ? ` ${JSON.stringify(l.metadata)}` : '';
      return `${l.timestamp} [${l.level}] ${l.source} — ${l.message}${meta}`;
    });
    downloadFile(`marketsuperbot-logs-${stamp}.txt`, lines.join('\n'), 'text/plain');
  };

  return (
    <div className="h-full min-h-0 flex flex-col p-3 gap-2">
      <div className="panel flex-1 min-h-0 flex flex-col">
        <header className="panel-header !h-auto !min-h-[38px] !py-1.5 flex-wrap gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Terminal className="w-4 h-4 text-acc shrink-0" />
            <h1 className="text-xs font-semibold uppercase tracking-wider whitespace-nowrap">Logs & Terminal</h1>
            <span className="text-[10px] font-mono text-mut whitespace-nowrap">
              {tf('{shown} / {total} ligne(s)', { shown: filtered.length, total: source.length })}
            </span>
            {paused && (
              <span className="chip border-warn/40 bg-warn/10 text-warn font-mono text-[10px] whitespace-nowrap">
                <Pause className="w-3 h-3" /> {tr('Flux figé')}
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5 flex-wrap justify-end">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-dim absolute left-2 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                value={logSearch}
                onChange={(e) => setLogSearch(e.target.value)}
                placeholder={tr('Recherche instantanée…')}
                className="h-7 w-[170px] sm:w-[220px] rounded-md border border-line bg-panel pl-7 pr-2 text-[11px] font-mono text-txt placeholder:text-dim focus:outline-none focus:border-acc/50"
              />
            </div>
            <button
              type="button"
              onClick={togglePause}
              className={cn(
                'btn-ghost whitespace-nowrap',
                paused ? 'border-warn/40 text-warn hover:text-warn hover:bg-warn/10' : ''
              )}
              title={paused ? tr('Reprendre le flux temps réel') : tr('Figer la console (le flux continue en arrière-plan)')}
            >
              {paused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
              <span className="hidden sm:inline">{paused ? tr('Reprendre') : 'Pause'}</span>
            </button>
            <button
              type="button"
              onClick={() => setLogAutoScroll(!logAutoScroll)}
              className={cn('btn-ghost whitespace-nowrap', logAutoScroll ? 'border-acc/40 text-acc hover:text-acc hover:bg-acc/10' : '')}
              title={tr('Défilement automatique vers le dernier événement')}
            >
              <ArrowDownToLine className="w-3.5 h-3.5" />
              <span className="hidden lg:inline">Auto</span>
            </button>
            <button type="button" onClick={handleClear} className="btn-ghost whitespace-nowrap" title={tr("Effacer la console locale (le fichier bot.log n'est pas supprimé)")}>
              <Trash2 className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Clear</span>
            </button>
            <button type="button" onClick={exportJson} className="btn-ghost whitespace-nowrap" title={tr('Exporter les lignes filtrées en JSON')}>
              <FileJson className="w-3.5 h-3.5" />
              <span className="hidden md:inline">JSON</span>
            </button>
            <button type="button" onClick={exportTxt} className="btn-ghost whitespace-nowrap" title={tr('Exporter les lignes filtrées en TXT')}>
              <FileText className="w-3.5 h-3.5" />
              <span className="hidden md:inline">TXT</span>
            </button>
          </div>
        </header>

        <div className="shrink-0 flex items-center gap-1 px-2.5 py-1.5 border-b border-line bg-panel/40 overflow-x-auto scrollbar-none">
          {FILTERS.map((f) => {
            const active = logFilter === f.id;
            const count = counts[f.id] ?? 0;
            return (
              <button
                key={f.id}
                type="button"
                onClick={() => setLogFilter(f.id)}
                className={cn(
                  'inline-flex items-center gap-1.5 h-6 px-2 rounded-md border text-[10.5px] font-mono transition-colors duration-150 whitespace-nowrap',
                  active ? 'border-acc/45 bg-acc/15 text-txt' : 'border-transparent text-mut hover:text-txt hover:bg-white/[0.04]'
                )}
                title={tf('Filtrer : {label}', { label: tr(f.label) })}
              >
                {tr(f.label)}
                <span className="text-[9.5px] text-dim tabular-nums">{count}</span>
              </button>
            );
          })}
          <span className="ml-auto hidden xl:inline text-[10px] text-dim whitespace-nowrap pr-1">
            {tr('Source : événements provider + tail bot.log (bruit stale ticks / health kill_switch filtré) · horodatage UTC')}
          </span>
        </div>

        <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto scrollbar-thin bg-[#070A0E] font-mono text-[11px] leading-[1.55]" data-tick={nowTick}>
          {chronological.length === 0 && (
            <div className="h-full min-h-[180px] flex flex-col items-center justify-center gap-1 text-dim">
              <Download className="w-6 h-6 opacity-30" />
              <span className="text-[11px] font-sans">{tr('Aucune ligne ne correspond aux filtres.')}</span>
            </div>
          )}
          {chronological.map((l, idx) => {
            const style = LEVEL_STYLES[l.level] ?? LEVEL_STYLES.INFO;
            const hasMeta = l.metadata && Object.keys(l.metadata).length > 0;
            return (
              <div
                key={rowKeys[idx] ?? `${l.timestamp}-${idx}`}
                className="flex items-start gap-2 px-3 py-[3px] border-b border-white/[0.03] hover:bg-white/[0.025]"
                title={hasMeta ? JSON.stringify(l.metadata) : undefined}
              >
                <span className="text-dim shrink-0 tabular-nums">{formatUtcTime(l.timestamp, true)}</span>
                <span className={cn('shrink-0 w-[46px] text-center rounded px-1 text-[9.5px] font-bold leading-[1.6]', style.bg, style.text)}>{l.level}</span>
                <span className="shrink-0 w-[104px] text-mut truncate" title={l.source}>
                  {l.source}
                </span>
                <span className="text-txt/90 whitespace-pre-wrap break-words flex-1 min-w-0">
                  {l.message}
                  {hasMeta && (
                    <span className="text-dim text-[10px] ml-2 break-all">{JSON.stringify(l.metadata)}</span>
                  )}
                </span>
              </div>
            );
          })}
        </div>

        <footer className="shrink-0 px-3 h-7 flex items-center justify-between text-[10px] font-mono text-dim border-t border-line bg-panel/40">
          <span>
            {tr('Filtre')} <span className="text-mut">{logFilter}</span>
            {logSearch.trim() && (
              <>
                {' '}· {tr('recherche')} <span className="text-acc">« {logSearch.trim()} »</span>
              </>
            )}
          </span>
          <span>
            {tf('{n} ligne(s) affichée(s) · max 1500 en mémoire', { n: chronological.length })}
          </span>
        </footer>
      </div>
    </div>
  );
}
