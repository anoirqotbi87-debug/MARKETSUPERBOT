import { useEffect, useState } from 'react';
import { Clock, Pause, Play, Power, RotateCcw, ShieldAlert, X } from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { api } from '@/services/api';
import { cn, formatLag, formatUtcDateTime, utcClock } from '@/lib/format';
import { useUtcNow } from '@/hooks/useUtcNow';
import { tf, tr } from '@/lib/i18n';
import { ResetConsecutiveLossesModal } from '@/components/ResetConsecutiveLossesModal';

type ConfirmMode = 'activate' | 'deactivate';

const STATE_STYLES: Record<string, { label: string; short: string; cls: string; dot: string }> = {
  RUNNING: { label: 'RUNNING', short: 'RUN', cls: 'text-ok bg-ok/10 border-ok/25', dot: 'bg-ok' },
  PAUSED: { label: 'PAUSED', short: 'PAUSE', cls: 'text-warn bg-warn/10 border-warn/25', dot: 'bg-warn' },
  KILL_SWITCH_ACTIVE: { label: 'KILL SWITCH', short: 'KILL', cls: 'text-bad bg-bad/15 border-bad/40', dot: 'bg-bad' },
  DEGRADED: { label: 'DEGRADED', short: 'DEGR', cls: 'text-bad bg-bad/10 border-bad/30', dot: 'bg-bad' },
};

function KillConfirmModal({
  mode,
  config,
  busy,
  onCancel,
  onConfirm,
}: {
  mode: ConfirmMode;
  config: { max_drawdown_pct?: number; max_daily_loss_pct?: number; ml_confidence_threshold?: number } | null;
  busy: boolean;
  onCancel: () => void;
  onConfirm: (resetAnchors: boolean) => void;
}) {
  const account = useTelemetryStore((s) => s.account);
  const [ack, setAck] = useState(false);
  const [resetAnchors, setResetAnchors] = useState(true);
  useEffect(() => {
    setAck(false);
    setResetAnchors(true);
  }, [mode]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) onCancel();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onCancel]);
  const activating = mode === 'activate';
  const maxDd = account?.max_drawdown_pct ?? null;
  const maxDdThreshold = config?.max_drawdown_pct ?? null;
  const dailyDd = account?.daily_drawdown_pct ?? null;
  const dailyThreshold = config?.max_daily_loss_pct ?? null;
  const ddOver = maxDd !== null && maxDdThreshold !== null && maxDd >= maxDdThreshold;
  const dailyOver = dailyDd !== null && dailyThreshold !== null && dailyDd >= dailyThreshold;
  const rearmLikely = ddOver || dailyOver;
  return (
    <div
      className="fixed inset-0 z-[90] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="kill-confirm-title"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div className={cn('w-full max-w-md rounded-xl border bg-card shadow-2xl animate-view-in', activating ? 'border-bad/40' : 'border-warn/40')}>
        <div className="flex items-center justify-between px-4 h-11 border-b border-line">
          <div className="flex items-center gap-2">
            <ShieldAlert className={cn('w-4 h-4', activating ? 'text-bad' : 'text-warn')} />
            <h2 id="kill-confirm-title" className="text-sm font-semibold">{activating ? tr('Activer le Kill Switch') : tr('Réinitialiser le Kill Switch')}</h2>
          </div>
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            aria-label={tr('Fermer la fenêtre de confirmation')}
            className="inline-flex items-center justify-center w-7 h-7 rounded text-mut hover:text-txt hover:bg-white/[0.06] transition-colors disabled:opacity-40"
            title={tr('Fermer (Échap)')}
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-4 space-y-3 text-xs text-mut leading-relaxed">
          {activating ? (
            <>
              <p>
                {tr('Toute nouvelle entrée sera bloquée immédiatement et le bot passera en état')}{' '}
                <span className="text-bad font-mono">KILL_SWITCH_ACTIVE</span>.
              </p>
              <p>
                {tr('Les positions ouvertes')} <span className="text-txt font-medium">{tr('ne sont pas fermées automatiquement')}</span>{' '}
                {tr('par le kill-switch. Vérifiez-les et clôturez-les manuellement si nécessaire.')}
              </p>
            </>
          ) : (
            <>
              <p>
                {tr('Le kill-switch est réarmé, mais le bot reste en')} <span className="text-warn font-mono">PAUSE</span>
                {tr(': aucune nouvelle entrée ne reprendra avant un clic explicite sur')} <span className="text-txt font-medium">Start</span>.
              </p>
              <div className="rounded-lg border border-line bg-panel p-2.5 font-mono text-[11px] space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-dim">{tr('Drawdown max (cumulé)')}</span>
                  <span className={ddOver ? 'text-bad font-semibold' : 'text-txt'}>
                    {maxDd !== null ? `${maxDd.toFixed(2)}%` : '—'} / seuil {maxDdThreshold !== null ? `${maxDdThreshold.toFixed(1)}%` : '—'}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-dim">{tr('Perte journalière')}</span>
                  <span className={dailyOver ? 'text-bad font-semibold' : 'text-txt'}>
                    {dailyDd !== null ? `${dailyDd.toFixed(2)}%` : '—'} / seuil {dailyThreshold !== null ? `${dailyThreshold.toFixed(1)}%` : '—'}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-dim">{tr('Équité actuelle')}</span>
                  <span className="text-txt">{account ? `${account.equity_raw.toFixed(2)} ${account.currency}` : '—'}</span>
                </div>
              </div>
              <label className="flex items-start gap-2 rounded-lg border border-line bg-panel p-2.5 cursor-pointer text-txt">
                <input
                  type="checkbox"
                  checked={resetAnchors}
                  onChange={(e) => setResetAnchors(e.target.checked)}
                  className="mt-0.5 accent-acc"
                />
                <span className="text-[11px]">
                  {tr('Remettre aussi les compteurs de risque à zéro (ancres journalière / pic = équité actuelle). Recommandé si un seuil est dépassé, sinon le RiskGuard re-déclenchera le kill-switch. Les positions ouvertes ne sont ni fermées ni modifiées.')}
                </span>
              </label>
              {resetAnchors ? (
                <p>
                  {tr("Les ancres seront fixées à l'équité actuelle : le drawdown repart de zéro et le RiskGuard ne re-déclenchera pas immédiatement. Le bot reste en pause jusqu'à")} <span className="text-txt font-medium">Start</span>.
                </p>
              ) : (
                <p>
                  {tr('Le RiskGuard réévalue ces seuils en continu : si un seuil est encore dépassé, le kill-switch se redéclenchera automatiquement.')}
                </p>
              )}
              {!resetAnchors && rearmLikely && (
                <p className="rounded-md border border-bad/35 bg-bad/10 px-2.5 py-2 text-bad" role="alert">
                  {tr("Seuil actuellement dépassé. Le drawdown max est un peak-to-valley cumulé : il ne se réinitialise pas au reset du kill-switch, donc un re-déclenchement est très probable tant que le compte n'a pas récupéré ou que l'ancrage n'a pas été renouvelé.")}
                </p>
              )}
              <p>{tr('Les positions existantes ne sont ni fermées ni modifiées.')}</p>
            </>
          )}
          <label className="flex items-start gap-2 rounded-lg border border-line bg-panel p-2.5 cursor-pointer text-txt">
            <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="mt-0.5 accent-acc" />
            <span className="text-[11px]">
              {activating
                ? tr('Je confirme vouloir bloquer les nouvelles entrées (kill-switch).')
                : tr("Je confirme vouloir réinitialiser le kill-switch, comprendre que le bot restera en pause et qu'un re-déclenchement est possible.")}
            </span>
          </label>
        </div>
        <div className="flex items-center justify-end gap-2 px-4 py-3 border-t border-line">
          <button type="button" onClick={onCancel} className="btn-ghost" disabled={busy}>
            {tr('Annuler')}
          </button>
          <button
            type="button"
            onClick={() => onConfirm(resetAnchors)}
            disabled={!ack || busy}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-md px-3 h-8 text-xs font-semibold transition-colors duration-150 disabled:opacity-40 disabled:pointer-events-none',
              activating ? 'bg-bad text-white hover:bg-bad/90' : 'bg-warn text-black hover:bg-warn/90'
            )}
          >
            {activating ? <Power className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
            {busy ? tr('En cours…') : activating ? tr('Activer le Kill Switch') : tr('Réinitialiser le Kill Switch')}
          </button>
        </div>
      </div>
    </div>
  );
}

export function CommandBar() {
  const now = useUtcNow(1000);
  const account = useTelemetryStore((s) => s.account);
  const health = useTelemetryStore((s) => s.health);
  const config = useTelemetryStore((s) => s.config);
  const wsConnected = useTelemetryStore((s) => s.wsConnected);
  const wsConnecting = useTelemetryStore((s) => s.wsConnecting);
  const wsError = useTelemetryStore((s) => s.wsError);
  const [confirmMode, setConfirmMode] = useState<ConfirmMode | null>(null);
  const [lossResetOpen, setLossResetOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    if (!actionError) return;
    const id = window.setTimeout(() => setActionError(null), 4500);
    return () => window.clearTimeout(id);
  }, [actionError]);

  const botState = health?.bot_state ?? 'UNKNOWN';
  const killActive = botState === 'KILL_SWITCH_ACTIVE';
  const running = botState === 'RUNNING';
  const paused = botState === 'PAUSED';
  const botConsecutive = account?.bot_consecutive_losses ?? 0;
  const consecutiveLimit = config?.risk_bot_max_consecutive_losses ?? 0;
  const lossGate = !killActive && consecutiveLimit > 0 && botConsecutive >= consecutiveLimit;
  const stateStyle = STATE_STYLES[botState] ?? { label: botState, short: botState.slice(0, 6), cls: 'text-mut bg-white/[0.04] border-line', dot: 'bg-dim' };

  const wsDot = wsConnected ? 'bg-ok' : wsConnecting ? 'bg-warn' : 'bg-bad';
  const mt5Dot = !health ? 'bg-dim' : health.mt5_connected ? 'bg-ok' : 'bg-bad';
  const lagFrozen = botState === 'KILL_SWITCH_ACTIVE' || botState === 'PAUSED';
  const lagHigh = !lagFrozen && Boolean(health && health.tick_lag_ms > 120000);
  const statusTooltip = [
    `WebSocket: ${wsConnected ? tr('connecté') : wsConnecting ? tr('connexion…') : tr('déconnecté')}${wsError ? ` (${wsError})` : ''}`,
    `MT5: ${!health ? tr('inconnu') : health.mt5_connected ? tr('connecté') : tr('déconnecté')}`,
    `Ping: ${health ? `${health.ping_ms} ms` : '—'}`,
    lagFrozen
      ? tf('Tick lag: cycle en pause ({state}) — ticks non rafraîchis', { state: botState })
      : `Tick lag: ${health ? formatLag(health.tick_lag_ms) : '—'}`,
    `${tr('État')}: ${botState}`,
    `${tr('Mode')}: ${health?.execution_mode ?? '—'}`,
  ].join(' · ');

  const runAction = async (fn: () => Promise<unknown>, label: string) => {
    setBusy(true);
    setActionError(null);
    try {
      await fn();
    } catch (err) {
      setActionError(`${label}: ${err instanceof Error ? err.message : tr('erreur inconnue')}`);
    } finally {
      setBusy(false);
    }
  };

  const handleConfirm = async (resetAnchors: boolean) => {
    const mode = confirmMode;
    if (!mode) return;
    setBusy(true);
    setActionError(null);
    try {
      if (mode === 'deactivate' && resetAnchors) {
        const res = await api.resetRisk(true);
        if (res && res.ok === false) {
          throw new Error(tr('Le backend a refusé la réinitialisation des ancres de risque'));
        }
      } else {
        const res = await api.controlKillSwitch(mode === 'activate');
        if (res && res.ok === false) {
          throw new Error(tr('Le backend a refusé la commande kill-switch'));
        }
      }
      setConfirmMode(null);
    } catch (err) {
      setActionError(`${mode === 'activate' ? 'Kill Switch' : tr('Réinitialisation')}: ${err instanceof Error ? err.message : tr('erreur inconnue')}`);
      setConfirmMode(null);
    } finally {
      setBusy(false);
    }
  };

  const modeLabel = account?.account_mode ?? '—';
  const modeCls =
    modeLabel === 'REAL_CENT'
      ? 'text-amber-300 bg-amber-400/10 border-amber-400/25'
      : modeLabel === 'REAL_STANDARD'
        ? 'text-bad bg-bad/10 border-bad/25'
        : modeLabel === 'DEMO'
          ? 'text-sky-400 bg-sky-400/10 border-sky-400/25'
          : 'text-mut bg-white/[0.04] border-line';

  return (
    <>
      <header className="h-12 shrink-0 flex items-center justify-between gap-1.5 sm:gap-2 px-2 sm:px-3 border-b border-line bg-card/80 backdrop-blur-sm overflow-hidden">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-sm font-semibold tracking-tight whitespace-nowrap hidden sm:inline">MARKETSUPERBOT</span>
          <span className="hidden 2xl:inline text-[10px] text-dim font-mono whitespace-nowrap">Exness MT5 · Cent</span>
          <span
            className={cn('chip font-mono whitespace-nowrap', modeCls)}
            title={account ? tf('Compte {login}@{server} · {cur}', { login: account.login ?? '—', server: account.server ?? '—', cur: account.currency }) : tr('Compte inconnu')}
          >
            <span className={cn('w-1.5 h-1.5 rounded-full', account?.account_mode === 'REAL_CENT' ? 'bg-amber-400' : 'bg-current')} />
            {modeLabel}
            {account?.login ? <span className="hidden 2xl:inline text-mut">· {account.login}</span> : null}
          </span>
          <span role="status" aria-live="polite" className="contents">
            {actionError && (
              <span role="alert" className="chip border-bad/40 bg-bad/10 text-bad max-w-[220px] truncate" title={actionError}>
                {actionError}
              </span>
            )}
          </span>
        </div>

        <div className="flex items-center gap-1 sm:gap-2 min-w-0">
          <div
            className="chip font-mono whitespace-nowrap px-1.5 sm:px-2"
            title={statusTooltip}
            aria-label={statusTooltip}
          >
            <span className="relative inline-flex w-2 h-2">
              <span className={cn('w-2 h-2 rounded-full animate-dot-pulse', wsDot)} />
            </span>
            <span className="hidden sm:inline text-[10px] text-mut">WS</span>
            <span className="hidden sm:inline text-dim">/</span>
            <span className="relative inline-flex w-2 h-2">
              <span className={cn('w-2 h-2 rounded-full animate-dot-pulse', mt5Dot)} />
            </span>
            <span className="hidden sm:inline text-[10px] text-mut">MT5</span>
            {health && (
              <span
                className={cn('hidden xl:inline text-[10px] ml-1', lagFrozen ? 'text-mut' : lagHigh ? 'text-warn' : 'text-dim')}
                title={
                  lagFrozen
                    ? tf("Cycle en pause ({state}) : les ticks ne sont plus rafraîchis, ce lag n'est pas une anomalie.", { state: botState })
                    : lagHigh
                      ? tr('Ticks MT5 anciens (HealthWatchdog : seuil 120 s).')
                      : undefined
                }
              >
                {health.ping_ms}ms · {lagFrozen ? tr('ticks gelés (pause)') : `lag ${formatLag(health.tick_lag_ms)}`}
              </span>
            )}
          </div>

          <span
            className={cn('chip font-mono whitespace-nowrap', stateStyle.cls)}
            title={tf('État bot: {state} · Algo trading: {algo} · Mode: {mode}', { state: botState, algo: health?.algo_trading_enabled ? tr('activé') : tr('désactivé'), mode: health?.execution_mode ?? '—' })}
          >
            <span className={cn('w-1.5 h-1.5 rounded-full animate-dot-pulse', stateStyle.dot)} />
            <span className="hidden sm:inline">{stateStyle.label}</span>
            <span className="sm:hidden">{stateStyle.short}</span>
          </span>

          <span
            className="hidden xl:inline-flex items-center gap-1.5 font-mono text-[11px] text-mut whitespace-nowrap px-1.5"
            title={formatUtcDateTime(now)}
          >
            <Clock className="w-3.5 h-3.5 text-dim" />
            {utcClock(now)} <span className="text-[9px] text-dim">UTC</span>
          </span>

          <div className="w-px h-5 bg-line mx-0.5 hidden sm:block" />

          <button
            type="button"
            className="btn-ghost whitespace-nowrap"
            disabled={busy || !health || killActive || running}
            onClick={() => runAction(() => api.controlStart(), 'Start')}
            title={killActive ? tr('Kill-switch actif : réinitialisez-le avant de démarrer') : tr('Démarrer le bot')}
          >
            <Play className="w-3.5 h-3.5" />
            <span className="hidden lg:inline">Start</span>
          </button>
          <button
            type="button"
            className="btn-ghost whitespace-nowrap"
            disabled={busy || !health || killActive || paused || !running}
            onClick={() => runAction(() => api.controlPause(), 'Pause')}
            title={killActive ? tr('Kill-switch actif') : tr('Mettre le bot en pause')}
          >
            <Pause className="w-3.5 h-3.5" />
            <span className="hidden lg:inline">Pause</span>
          </button>
          {lossGate && (
            <button
              type="button"
              className="inline-flex items-center justify-center gap-1.5 rounded-md px-2.5 h-7 text-xs font-semibold border transition-colors duration-150 whitespace-nowrap bg-warn/15 text-warn border-warn/40 hover:bg-warn/25"
              disabled={busy || !health}
              onClick={() => setLossResetOpen(true)}
              title={tr('Réinitialiser le compteur de SL consécutifs (gel des entrées, sans kill-switch)')}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">{tf('Reset SL ({n}/{max})', { n: botConsecutive, max: consecutiveLimit })}</span>
            </button>
          )}
          <button
            type="button"
            className={cn(
              'inline-flex items-center justify-center gap-1.5 rounded-md px-2.5 h-7 text-xs font-semibold border transition-colors duration-150 whitespace-nowrap',
              killActive
                ? 'bg-warn/15 text-warn border-warn/40 hover:bg-warn/25'
                : 'bg-bad/10 text-bad border-bad/35 hover:bg-bad/20'
            )}
            disabled={busy || !health}
            onClick={() => setConfirmMode(killActive ? 'deactivate' : 'activate')}
            title={killActive ? tr('Réinitialiser le kill-switch (confirmation requise)') : tr('Activer le kill-switch (confirmation requise)')}
          >
            {killActive ? <ShieldAlert className="w-3.5 h-3.5" /> : <Power className="w-3.5 h-3.5" />}
            <span className="hidden sm:inline">{killActive ? tr('Réinitialiser') : 'Kill Switch'}</span>
          </button>
        </div>
      </header>

      {confirmMode && (
        <KillConfirmModal
          mode={confirmMode}
          config={config}
          busy={busy}
          onCancel={() => setConfirmMode(null)}
          onConfirm={handleConfirm}
        />
      )}
      {lossResetOpen && <ResetConsecutiveLossesModal onClose={() => setLossResetOpen(false)} />}
    </>
  );
}
