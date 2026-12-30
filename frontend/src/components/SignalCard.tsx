import { useMemo } from 'react';
import { Brain, CheckCircle2, MinusCircle } from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { cn, formatUtcTime } from '@/lib/format';
import { CollapsibleSection } from '@/components/CollapsibleSection';
import { tf, tr } from '@/lib/i18n';

export function SignalCard() {
  const signalsMap = useTelemetryStore((s) => s.signals);
  const config = useTelemetryStore((s) => s.config);
  const health = useTelemetryStore((s) => s.health);
  const selectedSymbol = useTelemetryStore((s) => s.selectedSymbol);
  const setSelectedSymbol = useTelemetryStore((s) => s.setSelectedSymbol);

  const threshold = config?.ml_confidence_threshold ?? null;

  const rows = useMemo(() => {
    const list: Array<{ symbol: string; signal: 'BUY' | 'SELL' | 'NONE'; confidence: number; time: number; regime: string }> = [];
    signalsMap.forEach((arr, symbol) => {
      if (!arr || arr.length === 0) return;
      const last = arr[arr.length - 1];
      list.push({ symbol, signal: last.signal, confidence: last.confidence, time: last.time, regime: last.regime });
    });
    return list.sort((a, b) => (a.symbol === selectedSymbol ? -1 : b.symbol === selectedSymbol ? 1 : a.symbol.localeCompare(b.symbol)));
  }, [signalsMap, selectedSymbol]);

  const actionable = useMemo(() => {
    const all: Array<{ symbol: string; signal: 'BUY' | 'SELL'; confidence: number; time: number; regime: string }> = [];
    signalsMap.forEach((arr, symbol) => {
      (arr || []).forEach((s) => {
        if (s.signal === 'BUY' || s.signal === 'SELL') all.push({ symbol, signal: s.signal, confidence: s.confidence, time: s.time, regime: s.regime });
      });
    });
    return all.sort((a, b) => b.time - a.time);
  }, [signalsMap]);

  const latest = actionable[0] ?? null;
  const engineMode = config?.signal_engine_mode ?? '—';
  const engineOff = engineMode === 'OFF';

  return (
    <CollapsibleSection
      id="cockpit-signal"
      title={tr('Signal ML')}
      icon={Brain}
      defaultOpen
      className="flex flex-col shrink-0"
      headerClassName="h-9 flex-nowrap"
      meta={
        <span className="text-[10px] font-mono text-mut shrink-0" title={tr('Seuil de confiance ML (config live)')}>
          {tr('seuil')} {threshold !== null ? `${(threshold * 100).toFixed(0)}%` : '—'}
        </span>
      }
      bodyClassName="p-2.5 space-y-2.5"
    >
        <div className="rounded-lg border border-line bg-panel/60 p-2.5">
          {latest ? (
            <>
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <span
                    className={cn(
                      'text-[11px] font-bold font-mono px-2 py-0.5 rounded leading-none',
                      latest.signal === 'BUY' ? 'bg-ok/15 text-ok' : 'bg-bad/15 text-bad'
                    )}
                  >
                    {latest.signal}
                  </span>
                  <span className="font-mono text-xs font-semibold text-txt">{latest.symbol}</span>
                </div>
                <span className="font-mono text-sm font-semibold tabular-nums text-txt">{(latest.confidence * 100).toFixed(1)}%</span>
              </div>
              <div className="mt-2 h-1.5 rounded-full bg-white/[0.06] overflow-hidden relative" title={tr('Confiance vs seuil')}>
                <div
                  className={cn('h-full rounded-full transition-all duration-300', threshold !== null && latest.confidence >= threshold ? 'bg-ok' : 'bg-warn')}
                  style={{ width: `${Math.min(Math.max(latest.confidence, 0), 1) * 100}%` }}
                />
                {threshold !== null && threshold <= 1 && (
                  <div className="absolute top-0 bottom-0 w-px bg-white/50" style={{ left: `${threshold * 100}%` }} />
                )}
              </div>
              <div className="mt-2 flex items-center justify-between text-[10px] font-mono">
                {threshold !== null ? (
                  latest.confidence >= threshold ? (
                    <span className="inline-flex items-center gap-1 text-ok">
                      <CheckCircle2 className="w-3 h-3" /> {tr('Au-dessus du seuil')}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-warn">
                      <MinusCircle className="w-3 h-3" /> {tr('Sous le seuil')}
                    </span>
                  )
                ) : (
                  <span className="text-dim">{tr('Seuil non chargé')}</span>
                )}
                <span className="text-dim">
                  {latest.regime ? `${latest.regime} · ` : ''}
                  {formatUtcTime(latest.time * 1000)} UTC
                </span>
              </div>
            </>
          ) : (
            <div className="text-[11px] text-dim py-1">{tr('Aucun signal BUY/SELL reçu dans le flux courant.')}</div>
          )}
        </div>

        <div className="space-y-1">
          {rows.length === 0 && <div className="text-[10.5px] text-dim text-center py-1">{tr('En attente des signaux par symbole…')}</div>}
          {rows.map((row) => {
            const valid = row.signal !== 'NONE' && threshold !== null && row.confidence >= threshold;
            return (
              <button
                key={row.symbol}
                type="button"
                onClick={() => setSelectedSymbol(row.symbol)}
                className={cn(
                  'w-full flex items-center justify-between gap-2 rounded-md px-2 py-1 border text-[10.5px] font-mono transition-colors duration-150',
                  row.symbol === selectedSymbol ? 'border-acc/35 bg-acc/[0.06]' : 'border-transparent hover:bg-white/[0.03]'
                )}
                title={`${row.symbol}: ${row.signal} ${(row.confidence * 100).toFixed(1)}%${row.regime ? ` · ${tf('régime {regime}', { regime: row.regime })}` : ''} · ${formatUtcTime(row.time * 1000)} UTC`}
              >
                <span className="text-mut w-[74px] text-left truncate">{row.symbol}</span>
                <span
                  className={cn(
                    'px-1.5 py-0.5 rounded leading-none text-[9.5px] font-bold',
                    row.signal === 'BUY'
                      ? 'bg-ok/15 text-ok'
                      : row.signal === 'SELL'
                        ? 'bg-bad/15 text-bad'
                        : 'bg-white/[0.05] text-dim'
                  )}
                >
                  {row.signal}
                </span>
                <span className="tabular-nums text-txt flex-1 text-right">{(row.confidence * 100).toFixed(0)}%</span>
                <span className={cn('w-1.5 h-1.5 rounded-full shrink-0', valid ? 'bg-ok' : row.signal === 'NONE' ? 'bg-dim' : 'bg-warn')} />
              </button>
            );
          })}
        </div>

        <div className="flex items-center justify-between text-[10px] font-mono text-dim border-t border-line pt-2">
          <span>
            {tr('Moteur')} <span className={engineOff ? 'text-warn' : 'text-acc'}>{engineMode}</span>
          </span>
          <span>{tr('Mode')} {health?.execution_mode ?? '—'}</span>
        </div>
    </CollapsibleSection>
  );
}
