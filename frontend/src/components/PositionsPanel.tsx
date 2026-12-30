import { useState } from 'react';
import { Briefcase, Loader2, X } from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { api } from '@/services/api';
import type { PositionItem } from '@/types/telemetry';
import { cn, formatDuration, formatPrice, formatSigned } from '@/lib/format';
import { useValueFlash } from '@/hooks/useValueFlash';
import { CollapsibleSection } from '@/components/CollapsibleSection';
import { tf, tr } from '@/lib/i18n';

type ConfirmState = { kind: 'one'; pos: PositionItem } | { kind: 'all' } | null;

function PnlValue({ pos }: { pos: PositionItem }) {
  const flash = useValueFlash(pos.profit_raw);
  return (
    <div
      className={cn(
        'text-right font-mono leading-none rounded px-1 -mx-1',
        pos.profit_raw > 0 ? 'text-ok' : pos.profit_raw < 0 ? 'text-bad' : 'text-txt',
        flash === 'up' && 'animate-flash-up',
        flash === 'down' && 'animate-flash-down'
      )}
    >
      <div className="text-[13px] font-semibold tabular-nums">{formatSigned(pos.profit_raw)}</div>
      <div className="text-[9.5px] text-mut mt-0.5 tabular-nums">{formatSigned(pos.profit_standard)} std</div>
    </div>
  );
}

export function PositionsPanel() {
  const positions = useTelemetryStore((s) => s.positions);
  const account = useTelemetryStore((s) => s.account);
  const health = useTelemetryStore((s) => s.health);
  const selectedSymbol = useTelemetryStore((s) => s.selectedSymbol);
  const pendingLevels = useTelemetryStore((s) => s.pendingLevels);
  const setSelectedSymbol = useTelemetryStore((s) => s.setSelectedSymbol);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const cur = account?.currency ?? '';
  const isCent = Boolean(account && account.cent_scale > 1);
  const totalRaw = positions.reduce((sum, p) => sum + p.profit_raw, 0);
  const totalStd = positions.reduce((sum, p) => sum + p.profit_standard, 0);

  const doClose = async () => {
    if (!confirm) return;
    setBusy(true);
    setError(null);
    try {
      if (confirm.kind === 'one') {
        const res = await api.closePosition(confirm.pos.ticket);
        if (res && res.ok === false) throw new Error(tr('Clôture refusée par le backend'));
      } else {
        const res = await api.closeAllPositions();
        if (res && res.ok === false) throw new Error(tr('Clôture globale partiellement ou totalement refusée'));
      }
      setConfirm(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : tr('Erreur de clôture'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <CollapsibleSection
        id="cockpit-positions"
        title={tr('Positions')}
        icon={Briefcase}
        defaultOpen
        className="flex flex-col shrink-0"
        headerClassName="h-9 flex-nowrap"
        badge={<span className="text-[10px] font-mono text-mut px-1.5 rounded bg-white/[0.05]">{positions.length}</span>}
        actions={
          <>
            {positions.length > 0 && (
              <span className={cn('text-[10.5px] font-mono tabular-nums', totalRaw > 0 ? 'text-ok' : totalRaw < 0 ? 'text-bad' : 'text-mut')} title={tf('Total flottant {pnl} {cur}', { pnl: formatSigned(totalRaw), cur })}>
                {formatSigned(totalRaw)} {cur}
              </span>
            )}
            {positions.length > 0 && (
              <button
                type="button"
                onClick={() => setConfirm({ kind: 'all' })}
                className="text-[10px] font-medium text-mut hover:text-bad transition-colors"
                title={tr('Tout clôturer (confirmation requise)')}
              >
                {tr('Tout clôturer')}
              </button>
            )}
          </>
        }
      >
        {error && <div className="px-2.5 py-1 text-[10.5px] font-mono text-bad bg-bad/10 border-b border-bad/25 truncate">{error}</div>}

        <div className="max-h-[380px] xl:max-h-[420px] overflow-y-auto scrollbar-thin p-2 space-y-2">
        {positions.length === 0 && (
          <div className="py-6 text-center text-[11px] text-dim">
            {tr('Aucune position ouverte.')}
            {health?.bot_state === 'KILL_SWITCH_ACTIVE' && <div className="mt-1 text-bad/80">{tr('Kill-switch actif — nouvelles entrées bloquées.')}</div>}
          </div>
        )}
        {positions.map((pos) => {
          const active = pos.symbol === selectedSymbol;
          const pending = Boolean(pendingLevels[pos.ticket]);
          return (
            <article
              key={pos.ticket}
              onClick={() => setSelectedSymbol(pos.symbol)}
              className={cn(
                'group rounded-lg border bg-panel/60 p-2 cursor-pointer transition-colors duration-150',
                active ? 'border-acc/45 bg-acc/[0.06]' : 'border-line hover:border-lineStrong'
              )}
              title={tf('Cliquer pour afficher {symbol} sur le graphique', { symbol: pos.symbol })}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-1.5 min-w-0">
                  <span
                    className={cn(
                      'text-[9.5px] font-bold font-mono px-1.5 py-0.5 rounded leading-none tracking-wide',
                      pos.side === 'BUY' ? 'bg-ok/15 text-ok' : 'bg-bad/15 text-bad'
                    )}
                  >
                    {pos.side}
                  </span>
                  <span className="text-xs font-semibold font-mono text-txt truncate">{pos.symbol}</span>
                  <span className="text-[10px] font-mono text-mut">{pos.volume_lots.toFixed(2)}</span>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <PnlValue pos={pos} />
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setConfirm({ kind: 'one', pos });
                    }}
                    className="p-1 rounded text-dim hover:text-bad hover:bg-bad/10 transition-colors"
                    title={tf('Clôturer #{ticket}', { ticket: pos.ticket })}
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              <div className="mt-1.5 grid grid-cols-2 gap-x-3 gap-y-0.5 text-[10px] font-mono">
                <div className="flex items-center justify-between">
                  <span className="text-dim">{tr('Ticket')}</span>
                  <span className="text-mut">#{pos.ticket}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-dim">{tr('Durée')}</span>
                  <span className="text-mut">{formatDuration(pos.open_time)}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-dim">{tr('Entrée')}</span>
                  <span className="text-txt">{formatPrice(pos.open_price, pos.symbol)}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-dim">{tr('Actuel')}</span>
                  <span className="text-txt">{formatPrice(pos.current_price, pos.symbol)}</span>
                </div>
              </div>

              <div className="mt-1.5 flex items-center justify-between text-[10px] font-mono border-t border-line pt-1.5">
                <span className={pos.sl > 0 ? 'text-bad/90' : 'text-dim'}>
                  SL {pos.sl > 0 ? formatPrice(pos.sl, pos.symbol) : '—'}
                </span>
                <span className={pos.tp > 0 ? 'text-ok/90' : 'text-dim'}>
                  TP {pos.tp > 0 ? formatPrice(pos.tp, pos.symbol) : '—'}
                </span>
                {pending && (
                  <span className="inline-flex items-center gap-1 text-acc">
                    <Loader2 className="w-3 h-3 animate-spin" /> SL/TP
                  </span>
                )}
              </div>
            </article>
          );
        })}
        </div>
      </CollapsibleSection>

      {confirm && (
        <div className="fixed inset-0 z-[90] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-sm rounded-xl border border-bad/40 bg-card shadow-2xl animate-view-in">
            <div className="flex items-center justify-between px-4 h-11 border-b border-line">
              <h2 className="text-sm font-semibold text-bad">{tr('Confirmer la clôture')}</h2>
              <button type="button" onClick={() => !busy && setConfirm(null)} className="text-mut hover:text-txt" title={tr('Fermer')}>
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 text-xs text-mut leading-relaxed space-y-2">
              {confirm.kind === 'one' ? (
                <p>
                  {tr('Clôturer la position')} <span className="font-mono text-txt">#{confirm.pos.ticket}</span>{' '}
                  <span className="font-mono text-txt">{confirm.pos.symbol}</span>{' '}
                  <span className={confirm.pos.side === 'BUY' ? 'text-ok font-mono' : 'text-bad font-mono'}>{confirm.pos.side}</span>{' '}
                  <span className="font-mono text-txt">{confirm.pos.volume_lots.toFixed(2)} {tr('lot(s)')}</span> {tr('au marché ?')}
                </p>
              ) : (
                <p>
                  {tr('Clôturer')} <span className="text-bad font-semibold">{tf('{n} position(s) ouverte(s)', { n: positions.length })}</span>{' '}
                  {tr('au marché ? Cette action est irréversible et envoie des ordres réels au broker.')}
                </p>
              )}
              <p className="text-[11px] text-dim">{tr('PnL flottant actuel :')} {formatSigned(confirm.kind === 'one' ? confirm.pos.profit_raw : totalRaw)} {cur}{isCent ? ` (${formatSigned(confirm.kind === 'one' ? confirm.pos.profit_standard : totalStd)} std)` : ''}.</p>
            </div>
            <div className="flex items-center justify-end gap-2 px-4 py-3 border-t border-line">
              <button type="button" onClick={() => setConfirm(null)} className="btn-ghost" disabled={busy}>
                {tr('Annuler')}
              </button>
              <button
                type="button"
                onClick={doClose}
                disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-md px-3 h-8 text-xs font-semibold bg-bad text-white hover:bg-bad/90 disabled:opacity-40"
              >
                {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <X className="w-3.5 h-3.5" />}
                {busy ? tr('En cours…') : tr('Clôturer')}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
