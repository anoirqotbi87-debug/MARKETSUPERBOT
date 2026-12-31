import { useEffect, useState } from 'react';
import { CheckCircle2, RotateCcw, X } from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { api } from '@/services/api';
import { cn } from '@/lib/format';
import { tr } from '@/lib/i18n';

export function ResetConsecutiveLossesModal({ onClose }: { onClose: () => void }) {
  const account = useTelemetryStore((s) => s.account);
  const health = useTelemetryStore((s) => s.health);
  const config = useTelemetryStore((s) => s.config);
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onClose]);

  const consecutive = account?.bot_consecutive_losses ?? 0;
  const threshold = config?.risk_bot_max_consecutive_losses ?? 0;
  const killActive = Boolean(health?.kill_switch) || health?.bot_state === 'KILL_SWITCH_ACTIVE';

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.resetConsecutiveLosses();
      if (!res.ok) throw new Error(tr('Le backend a refusé la réinitialisation'));
      setDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : tr('Erreur inconnue'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[90] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="reset-consecutive-title"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div className="w-full max-w-md rounded-xl border border-warn/40 bg-card shadow-2xl animate-view-in">
        <div className="flex items-center justify-between px-4 h-11 border-b border-line">
          <div className="flex items-center gap-2">
            <RotateCcw className="w-4 h-4 text-warn" />
            <h2 id="reset-consecutive-title" className="text-sm font-semibold">
              {tr('Réinitialiser les SL consécutifs')}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label={tr('Fermer la fenêtre de réinitialisation des SL consécutifs')}
            className="inline-flex items-center justify-center w-7 h-7 rounded text-mut hover:text-txt hover:bg-white/[0.06] transition-colors disabled:opacity-40"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        {done ? (
          <div className="p-4 space-y-3 text-xs text-mut leading-relaxed">
            <div className="flex items-start gap-2 rounded-lg border border-ok/35 bg-ok/10 p-3 text-txt" role="status" aria-live="polite">
              <CheckCircle2 className="w-4 h-4 text-ok shrink-0 mt-0.5" />
              <div className="space-y-1">
                <div className="font-semibold text-ok">{tr('SL consécutifs réinitialisés')}</div>
                <div>
                  {tr('Le compteur est à 0 et le gel des entrées est levé. Le bot reste en')}{' '}
                  <span className="text-warn font-mono">PAUSE</span>
                  {tr(' : cliquez sur')} <span className="text-txt font-medium">Start</span>{' '}
                  {tr('pour reprendre les entrées. Les positions ouvertes n’ont pas été modifiées.')}
                </div>
              </div>
            </div>
            <div className="flex justify-end">
              <button type="button" onClick={onClose} className="btn-ghost">
                {tr('Fermer')}
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="p-4 space-y-3 text-xs text-mut leading-relaxed">
              <p>
                {tr('Le compteur de SL consécutifs du bot est remis à zéro et le gel des nouvelles entrées est levé, même lorsque le kill-switch est inactif. Les ancres de risque, le kill-switch et les positions ouvertes ne sont pas modifiés.')}
              </p>
              <div className="rounded-lg border border-line bg-panel p-2.5 font-mono text-[11px] space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-dim">{tr('Compteur de SL consécutifs')}</span>
                  <span className={cn('font-semibold', threshold > 0 && consecutive >= threshold ? 'text-bad' : 'text-txt')}>
                    {consecutive}/{threshold > 0 ? threshold : '—'}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-dim">{tr('Seuil configuré')}</span>
                  <span className="text-txt">{threshold > 0 ? threshold : tr('désactivé (0)')}</span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-dim">{tr('Kill-switch')}</span>
                  <span className={killActive ? 'text-bad' : 'text-txt'}>{killActive ? tr('actif') : tr('inactif')}</span>
                </div>
              </div>
              <p>
                {tr('Les positions ouvertes ne sont')} <span className="text-txt font-medium">{tr('ni fermées ni modifiées')}</span>
                {tr(' (SL/TP inchangés). Le bot reste en pause après l’opération : un clic sur Start est nécessaire pour reprendre les entrées.')}
              </p>
              {error && (
                <p className="rounded-md border border-bad/35 bg-bad/10 px-2.5 py-2 text-bad" role="alert">
                  {error}
                </p>
              )}
              <label className="flex items-start gap-2 rounded-lg border border-line bg-panel p-2.5 cursor-pointer text-txt">
                <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="mt-0.5 accent-acc" />
                <span className="text-[11px]">
                  {tr('Je confirme vouloir remettre le compteur de SL consécutifs à zéro (le bot reste en pause jusqu’à un clic sur Start).')}
                </span>
              </label>
            </div>
            <div className="flex items-center justify-end gap-2 px-4 py-3 border-t border-line">
              <button type="button" onClick={onClose} className="btn-ghost" disabled={busy}>
                {tr('Annuler')}
              </button>
              <button
                type="button"
                onClick={submit}
                disabled={!ack || busy}
                className="inline-flex items-center gap-1.5 rounded-md px-3 h-8 text-xs font-semibold transition-colors duration-150 bg-warn text-black hover:bg-warn/90 disabled:opacity-40 disabled:pointer-events-none"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                {busy ? tr('En cours…') : tr('Remettre à zéro')}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
