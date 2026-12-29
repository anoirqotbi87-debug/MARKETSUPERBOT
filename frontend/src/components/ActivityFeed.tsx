import { ArrowRight, ListTree } from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { LEVEL_STYLES, cn, formatUtcTime, stableLogKeys } from '@/lib/format';

export function ActivityFeed() {
  const logs = useTelemetryStore((s) => s.logs);
  const setActiveView = useTelemetryStore((s) => s.setActiveView);
  const items = logs.slice(0, 14);
  const keys = stableLogKeys(items);

  return (
    <section className="panel flex-1 min-h-0 flex flex-col">
      <header className="panel-header">
        <div className="flex items-center gap-1.5">
          <ListTree className="w-3.5 h-3.5 text-acc" />
          <span className="text-[11px] font-semibold uppercase tracking-wider text-txt">Activité</span>
        </div>
        <button
          type="button"
          onClick={() => setActiveView('logs')}
          className="inline-flex items-center gap-1 text-[10px] text-mut hover:text-acc transition-colors"
          title="Ouvrir Logs & Terminal"
        >
          Tout voir <ArrowRight className="w-3 h-3" />
        </button>
      </header>
      <div className="flex-1 min-h-0 overflow-y-auto scrollbar-thin divide-y divide-line/60">
        {items.length === 0 && <div className="p-3 text-[10.5px] text-dim text-center">Aucun événement.</div>}
        {items.map((entry, idx) => {
          const style = LEVEL_STYLES[entry.level] ?? LEVEL_STYLES.INFO;
          return (
            <div
              key={keys[idx] ?? `${entry.timestamp}-${idx}`}
              className="px-2.5 py-1.5 hover:bg-white/[0.025] transition-colors"
              title={`${entry.timestamp} · ${entry.source} · ${entry.message}`}
            >
              <div className="flex items-center gap-1.5 text-[9.5px] font-mono leading-none">
                <span className="text-dim">{formatUtcTime(entry.timestamp)}</span>
                <span className={cn('font-semibold', style.text)}>{entry.level}</span>
                <span className="text-mut truncate">{entry.source}</span>
              </div>
              <div className="mt-1 text-[10.5px] text-txt/85 leading-snug line-clamp-2 break-words">{entry.message}</div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
