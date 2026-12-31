import { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, Gauge, History, Lock, RotateCcw, ShieldAlert, ShieldCheck, X } from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { api } from '@/services/api';
import { LEVEL_STYLES, cn, formatSigned, formatUtcDateTime, formatUtcTime } from '@/lib/format';
import { tf, tr } from '@/lib/i18n';
import { computeRiskBases } from '@/lib/risk';
import { CollapsibleSection, SectionControls } from '@/components/CollapsibleSection';
import { ResetConsecutiveLossesModal } from '@/components/ResetConsecutiveLossesModal';

const RISK_SECTION_IDS = ['risk-main', 'risk-thresholds', 'risk-history'];

const KILL_REASON_LABELS: Record<string, string> = {
  max_daily_loss: 'Perte journalière totale (historique)',
  max_drawdown: 'Drawdown max total (historique)',
  bot_daily_loss: 'Perte journalière du bot',
  bot_drawdown: 'Drawdown du bot depuis son pic intraday',
  bot_consecutive_losses: 'SL consécutifs du bot',
  account_margin_level: 'Niveau de marge du compte trop bas',
  account_equity_low: 'Effondrement de l’équité du compte',
  manual: 'Arrêt manuel',
};

function extractKillReason(message: string): string | null {
  const m = /kill[- ]switch(?:\s+escalated)?\s*:\s*([a-z_]+)/i.exec(message);
  return m ? m[1].toLowerCase() : null;
}

const KILL_LOG_PATTERN =
  /kill[- ]switch|max_daily_loss|max_drawdown|bot_daily_loss|bot_drawdown|bot_consecutive_losses|account_margin_level|account_equity_low/i;

type Tone = 'ok' | 'warn' | 'bad' | 'idle';

const TONE_STROKE: Record<Tone, string> = {
  ok: '#10B981',
  warn: '#F59E0B',
  bad: '#EF4444',
  idle: '#5B6676',
};

const TONE_TEXT: Record<Tone, string> = {
  ok: 'text-ok',
  warn: 'text-warn',
  bad: 'text-bad',
  idle: 'text-mut',
};

function riskTone(ratio: number | null): Tone {
  if (ratio === null) return 'idle';
  if (ratio >= 1) return 'bad';
  if (ratio >= 0.7) return 'warn';
  return 'ok';
}

function ArcGauge({
  label,
  valuePct,
  thresholdPct,
  ratio,
  tone,
  caption,
  basis,
}: {
  label: string;
  valuePct: number | null;
  thresholdPct: number | null;
  ratio: number | null;
  tone: Tone;
  caption: string;
  basis?: string;
}) {
  const fill = ratio === null ? 0 : Math.min(Math.max(ratio, 0), 1) * 100;
  const ariaLabel = `${label}: ${valuePct !== null ? `${valuePct.toFixed(2)}%` : tr('indisponible')}${
    thresholdPct !== null ? `, ${tr('seuil')} ${thresholdPct.toFixed(1)}%` : ''
  }`;
  return (
    <div className="rounded-lg border border-line bg-panel/70 p-3 flex flex-col items-stretch min-w-0">
      <div className="self-start text-[10px] font-semibold uppercase tracking-wider text-dim">{label}</div>
      <div className="flex-1 flex items-center justify-center py-1">
        <div className="relative w-[172px] max-w-full aspect-square">
          <svg viewBox="0 0 180 180" className="block w-full h-full overflow-visible" role="img" aria-label={ariaLabel}>
            <circle cx="90" cy="90" r="72" fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="12" />
            <circle
              cx="90"
              cy="90"
              r="72"
              fill="none"
              stroke={TONE_STROKE[tone]}
              strokeWidth="12"
              strokeLinecap={fill > 0 ? 'round' : 'butt'}
              pathLength={100}
              strokeDasharray={`${fill} 100`}
              transform="rotate(-90 90 90)"
              style={{ transition: 'stroke-dasharray 300ms ease, stroke 200ms ease' }}
            />
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center px-8 text-center pointer-events-none">
            <div className={cn('font-mono text-[22px] sm:text-[24px] font-semibold tabular-nums leading-none', TONE_TEXT[tone])}>
              {valuePct !== null ? `${valuePct.toFixed(2)}%` : '—'}
            </div>
            <div className="mt-1.5 text-[10px] font-mono text-mut">
              {tr('Seuil')} <span className="text-txt">{thresholdPct !== null ? `${thresholdPct.toFixed(1)}%` : '—'}</span>
            </div>
            {ratio !== null && (
              <div className={cn('mt-0.5 text-[9.5px] font-mono leading-tight', TONE_TEXT[tone])}>
                {Math.min(Math.max(ratio, 0), 1) * 100 >= 99.5 ? tr('Seuil atteint') : tf('{p}% du seuil', { p: (ratio * 100).toFixed(0) })}
              </div>
            )}
          </div>
        </div>
      </div>
      {basis && <div className="text-[9.5px] font-mono text-mut text-center leading-tight mb-1">{basis}</div>}
      <p className="mt-1 text-[10.5px] text-mut text-center leading-snug">{caption}</p>
    </div>
  );
}

function ResetRiskModal({ onClose }: { onClose: () => void }) {
  const account = useTelemetryStore((s) => s.account);
  const health = useTelemetryStore((s) => s.health);
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ day_start_equity: number; peak_equity: number; date: string } | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onClose]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.resetRisk(true);
      if (!res.ok) throw new Error(tr('Le backend a refusé la réinitialisation'));
      if (res.anchors) {
        setResult({ day_start_equity: res.anchors.day_start_equity, peak_equity: res.anchors.peak_equity, date: res.anchors.date });
      } else {
        setResult({ day_start_equity: account?.equity_raw ?? 0, peak_equity: account?.equity_raw ?? 0, date: '' });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : tr('Erreur inconnue'));
    } finally {
      setBusy(false);
    }
  };

  const killActive = Boolean(health?.kill_switch) || health?.bot_state === 'KILL_SWITCH_ACTIVE';
  return (
    <div
      className="fixed inset-0 z-[90] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="reset-risk-title"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div className="w-full max-w-md rounded-xl border border-warn/40 bg-card shadow-2xl animate-view-in">
        <div className="flex items-center justify-between px-4 h-11 border-b border-line">
          <div className="flex items-center gap-2">
            <RotateCcw className="w-4 h-4 text-warn" />
            <h2 id="reset-risk-title" className="text-sm font-semibold">{tr('Réinitialiser les compteurs de risque')}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label={tr('Fermer la fenêtre de réinitialisation')}
            className="inline-flex items-center justify-center w-7 h-7 rounded text-mut hover:text-txt hover:bg-white/[0.06] transition-colors disabled:opacity-40"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        {result ? (
          <div className="p-4 space-y-3 text-xs text-mut leading-relaxed">
            <div className="flex items-start gap-2 rounded-lg border border-ok/35 bg-ok/10 p-3 text-txt" role="status" aria-live="polite">
              <CheckCircle2 className="w-4 h-4 text-ok shrink-0 mt-0.5" />
              <div className="space-y-1">
                <div className="font-semibold text-ok">{tr('Compteurs remis à zéro')}</div>
                <div className="font-mono text-[11px]">
                  {tf('Ancres du {date} : départ {dep} · pic {peak}', { date: result.date || tr('jour'), dep: result.day_start_equity.toFixed(2), peak: result.peak_equity.toFixed(2) })}
                </div>
                <div>
                  {tr('Kill-switch libéré. Le bot reste en')} <span className="text-warn font-mono">PAUSE</span>{tr(' : cliquez sur')}{' '}
                  <span className="text-txt font-medium">Start</span>{tr(" dans la barre du haut pour reprendre les entrées. Les positions ouvertes n'ont pas été modifiées.")}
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
                {tr("Cette action remet les compteurs de risque à zéro : le point de départ de la journée et le pic d'équité sont fixés à l'équité actuelle, et le kill-switch est libéré. Sans cela, le RiskGuard re-déclencherait le kill-switch dès que les seuils sont dépassés.")}
              </p>
              <div className="rounded-lg border border-line bg-panel p-2.5 font-mono text-[11px] space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-dim">{tr('Équité actuelle')}</span>
                  <span className="text-txt">
                    {account ? `${account.equity_raw.toFixed(2)} ${account.currency}` : '—'}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-dim">{tr('Drawdown max actuel')}</span>
                  <span className="text-txt">{account ? `${account.max_drawdown_pct.toFixed(2)}%` : '—'}</span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-dim">Kill-switch</span>
                  <span className={killActive ? 'text-bad' : 'text-txt'}>{killActive ? tr('actif') : tr('inactif')}</span>
                </div>
              </div>
              <p>
                {tr('Les positions ouvertes ne sont')} <span className="text-txt font-medium">{tr('ni fermées ni modifiées')}</span>{tr(" (SL/TP inchangés). Le bot reste en pause après l'opération : un clic sur Start est nécessaire pour reprendre les entrées.")}
              </p>
              {error && (
                <p className="rounded-md border border-bad/35 bg-bad/10 px-2.5 py-2 text-bad" role="alert">
                  {error}
                </p>
              )}
              <label className="flex items-start gap-2 rounded-lg border border-line bg-panel p-2.5 cursor-pointer text-txt">
                <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="mt-0.5 accent-acc" />
                <span className="text-[11px]">
                  {tr('Je confirme vouloir remettre les compteurs de risque à zéro (ancres = équité actuelle) et libérer le kill-switch.')}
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

function ThresholdRow({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="flex items-center justify-between gap-3 px-2.5 py-1.5 border-b border-line/60 last:border-b-0" title={hint}>
      <span className="text-[11px] text-mut">{label}</span>
      <span className="text-[11px] font-mono font-medium text-txt tabular-nums text-right">{value}</span>
    </div>
  );
}

export function RiskView() {
  const account = useTelemetryStore((s) => s.account);
  const health = useTelemetryStore((s) => s.health);
  const config = useTelemetryStore((s) => s.config);
  const logs = useTelemetryStore((s) => s.logs);
  const [resetOpen, setResetOpen] = useState(false);
  const [consecResetOpen, setConsecResetOpen] = useState(false);

  const dailyDd = account?.daily_drawdown_pct ?? null;
  const maxDd = account?.max_drawdown_pct ?? null;
  const dailyThreshold = config?.max_daily_loss_pct ?? null;
  const maxThreshold = config?.max_drawdown_pct ?? null;
  const marginUsage = account?.margin_usage_pct ?? null;
  const marginThreshold = config?.max_margin_usage_pct ?? null;

  const dailyRatio = dailyDd !== null && dailyThreshold !== null && dailyThreshold > 0 ? dailyDd / dailyThreshold : null;
  const maxRatio = maxDd !== null && maxThreshold !== null && maxThreshold > 0 ? maxDd / maxThreshold : null;
  const marginRatio = marginUsage !== null && marginThreshold !== null && marginThreshold > 0 ? marginUsage / marginThreshold : null;

  // Garde-fou a deux niveaux (bot scope magic + compte catastrophique).
  const botGuardEnabled = Boolean(account?.bot_guard_enabled ?? config?.risk_bot_guard_enabled ?? false);
  const botDailyLoss = account?.bot_daily_loss_pct ?? null;
  const botDrawdown = account?.bot_drawdown_pct ?? null;
  const botConsecutive = account?.bot_consecutive_losses ?? null;
  const botDailyThreshold = config?.risk_bot_max_daily_loss_pct ?? null;
  const botDrawdownThreshold = config?.risk_bot_max_drawdown_pct ?? null;
  const botConsecutiveThreshold = config?.risk_bot_max_consecutive_losses ?? null;
  const botDailyRatio =
    botDailyLoss !== null && botDailyThreshold !== null && botDailyThreshold > 0 ? botDailyLoss / botDailyThreshold : null;
  const botDrawdownRatio =
    botDrawdown !== null && botDrawdownThreshold !== null && botDrawdownThreshold > 0 ? botDrawdown / botDrawdownThreshold : null;
  const botConsecutiveRatio =
    botConsecutive !== null && botConsecutiveThreshold !== null && botConsecutiveThreshold > 0
      ? botConsecutive / botConsecutiveThreshold
      : null;
  const botConsecutiveTone: Tone = botConsecutiveRatio !== null ? riskTone(botConsecutiveRatio) : 'idle';
  const marginLevel = account?.account_margin_level_pct ?? null;
  const marginKillThreshold = config?.account_kill_margin_level_pct ?? 0;
  const equityDropKillThreshold = config?.account_kill_equity_drop_pct ?? 0;
  const marginKillActive = marginKillThreshold > 0;
  const equityDropKillActive = equityDropKillThreshold > 0;
  const marginKillTone: Tone =
    marginKillActive && marginLevel !== null
      ? marginLevel < marginKillThreshold
        ? 'bad'
        : marginLevel < marginKillThreshold * 1.5
          ? 'warn'
          : 'ok'
      : 'idle';
  const equityDropKillTone: Tone =
    equityDropKillActive && dailyDd !== null ? (dailyDd >= equityDropKillThreshold ? 'bad' : dailyDd >= equityDropKillThreshold * 0.7 ? 'warn' : 'ok') : 'idle';
  const bases = useMemo(() => computeRiskBases(account, config), [account, config]);
  const currency = account?.currency ?? '';
  const fmtEq = (value: number | null | undefined) =>
    value === null || value === undefined ? '—' : `${value.toFixed(2)}${currency ? ` ${currency}` : ''}`;

  const killActive = Boolean(health?.kill_switch) || health?.bot_state === 'KILL_SWITCH_ACTIVE';
  const lossGateActive =
    !killActive &&
    botConsecutive !== null &&
    botConsecutiveThreshold !== null &&
    botConsecutiveThreshold > 0 &&
    botConsecutive >= botConsecutiveThreshold;
  const killReason = health?.kill_reason ?? null;
  const killReasonLabel = killReason ? tr(KILL_REASON_LABELS[killReason] ?? killReason) : null;

  const triggers = useMemo(() => {
    return logs
      .filter(
        (l) =>
          (l.level === 'RISK' || l.level === 'WARN' || l.level === 'ERROR') &&
          KILL_LOG_PATTERN.test(l.message) &&
          !/health: kill_switch active/i.test(l.message)
      )
      .slice(0, 50);
  }, [logs]);

  const lastRiskLog = triggers[0] ?? null;
  const lastKillReason = lastRiskLog ? extractKillReason(lastRiskLog.message) : null;
  const lastKillReasonLabel = lastKillReason ? tr(KILL_REASON_LABELS[lastKillReason] ?? lastKillReason) : null;
  const riskGuardActive = Boolean(health?.active_agents?.some((a) => /riskguard/i.test(a)));

  const dailyCaption = (() => {
    if (dailyDd === null) return tr('Métrique indisponible.');
    if (dailyThreshold === null) return tr('Seuil indisponible (config non chargée).');
    if (botGuardEnabled) return tr('Garde-fou BOT actif : cette jauge historique (équité totale) n’est plus évaluée par RiskGuard.');
    if (dailyDd >= dailyThreshold) return tr('Seuil de perte journalière dépassé — RiskGuard déclenche le kill-switch.');
    if (bases.aboveDayStart && bases.dayStartEquity !== null) {
      const delta = bases.dailyPnlRaw;
      if (delta !== null && delta > 0) {
        return tf('Équité au-dessus du départ ({equity}, {delta} {cur}) : aucune perte journalière, jauge à 0.', {
          equity: fmtEq(bases.dayStartEquity),
          delta: formatSigned(delta),
          cur: currency,
        });
      }
      return tf('Équité au niveau du départ ({equity}) : aucune perte journalière.', { equity: fmtEq(bases.dayStartEquity) });
    }
    const trigger = bases.dailyTriggerEquity !== null ? tf(' · seuil à {eq}', { eq: fmtEq(bases.dailyTriggerEquity) }) : '';
    return tf('Marge restante : {m} pts de %{trigger}.', { m: (dailyThreshold - dailyDd).toFixed(2), trigger });
  })();

  const maxCaption = (() => {
    if (maxDd === null) return tr('Métrique indisponible.');
    if (maxThreshold === null) return tr('Seuil indisponible (config non chargée).');
    if (botGuardEnabled) return tr('Garde-fou BOT actif : cette jauge historique (équité totale) n’est plus évaluée par RiskGuard.');
    if (maxDd >= maxThreshold) return tr('Drawdown max (peak-to-valley) au-dessus du seuil — RiskGuard déclenche le kill-switch.');
    const trigger = bases.maxTriggerEquity !== null ? tf(' · seuil à {eq}', { eq: fmtEq(bases.maxTriggerEquity) }) : '';
    return tf('Marge restante : {m} pts de %{trigger}.', { m: (maxThreshold - maxDd).toFixed(2), trigger });
  })();

  const dailyBasis =
    bases.dayStartEquity !== null
      ? tf('Départ journée {eq} · PnL jour {pnl}', {
          eq: fmtEq(bases.dayStartEquity),
          pnl: bases.dailyPnlRaw !== null ? `${formatSigned(bases.dailyPnlRaw)} ${currency}` : '—',
        })
      : undefined;
  const maxBasis =
    bases.peakEquity !== null
      ? tf('Pic {peak} · Équité {eq}', { peak: fmtEq(bases.peakEquity), eq: fmtEq(bases.equity) })
      : undefined;

  const triggerOrderNote =
    bases.triggerOrder === null
      ? null
      : bases.triggerOrder === 'max'
        ? tf("Avec ces ancrages (pic {peak} vs départ {day}), le seuil Max DD ({maxThr} %) serait atteint à {maxTrig} avant le seuil Daily Loss ({dailyThr} %) à {dailyTrig} : il est donc normal que la jauge Max DD bouge en premier tant que l'équité reste au-dessus du départ.", {
            peak: fmtEq(bases.peakEquity),
            day: fmtEq(bases.dayStartEquity),
            maxThr: maxThreshold?.toFixed(1),
            maxTrig: fmtEq(bases.maxTriggerEquity),
            dailyThr: dailyThreshold?.toFixed(1),
            dailyTrig: fmtEq(bases.dailyTriggerEquity),
          })
        : bases.triggerOrder === 'daily'
          ? tf("Avec ces ancrages, le seuil Daily Loss ({dailyThr} %) serait atteint à {dailyTrig} avant le seuil Max DD ({maxThr} %) à {maxTrig}.", {
              dailyThr: dailyThreshold?.toFixed(1),
              dailyTrig: fmtEq(bases.dailyTriggerEquity),
              maxThr: maxThreshold?.toFixed(1),
              maxTrig: fmtEq(bases.maxTriggerEquity),
            })
          : tf("Avec ces ancrages, les seuils Daily Loss ({dailyThr} %) et Max DD ({maxThr} %) seraient atteints au même niveau d'équité ({trig}).", {
              dailyThr: dailyThreshold?.toFixed(1),
              maxThr: maxThreshold?.toFixed(1),
              trig: fmtEq(bases.dailyTriggerEquity),
            });

  return (
    <div className="h-full overflow-y-auto scrollbar-thin p-3 space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap px-0.5">
        <div className="flex items-center gap-1.5 flex-wrap text-[10.5px] text-mut min-w-0">
          <span className="font-semibold uppercase tracking-wider text-dim">Risk Management</span>
          <span className="text-dim hidden sm:inline">·</span>
          <span className="hidden sm:inline">{tr('Jauges live vs seuils, réinitialisation des compteurs et historique RiskGuard')}</span>
        </div>
        <SectionControls ids={RISK_SECTION_IDS} />
      </div>

      <CollapsibleSection
        id="risk-main"
        headingLevel={1}
        icon={ShieldAlert}
        title="Risk Management"
        defaultOpen
        actions={
          <>
            {lossGateActive && (
              <button
                type="button"
                onClick={() => setConsecResetOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-md px-2.5 h-7 text-xs font-semibold border bg-warn/15 text-warn border-warn/40 hover:bg-warn/25 whitespace-nowrap"
                title={tr('Réinitialiser le compteur de SL consécutifs (gel des entrées, sans kill-switch)')}
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">{tr('Réinitialiser SL consécutifs')}</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => setResetOpen(true)}
              className="btn-ghost whitespace-nowrap h-7"
              title={tr('Remettre les compteurs de risque à zéro (ancres = équité actuelle) et libérer le kill-switch, sans toucher aux positions')}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">{tr('Réinitialiser les compteurs')}</span>
            </button>
            <span className={cn('chip font-mono', killActive ? 'text-bad bg-bad/10 border-bad/30' : 'text-ok bg-ok/10 border-ok/25')}>
              <span className={cn('w-1.5 h-1.5 rounded-full', killActive ? 'bg-bad animate-dot-pulse' : 'bg-ok')} />
              {killActive ? tr('KILL SWITCH ACTIF') : health?.bot_state ?? '—'}
            </span>
          </>
        }
        bodyClassName="p-3 space-y-3"
      >
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
            <ArcGauge
              label={tr('Daily Drawdown (début de journée)')}
              valuePct={dailyDd}
              thresholdPct={dailyThreshold}
              ratio={dailyRatio}
              tone={riskTone(dailyRatio)}
              basis={dailyBasis}
              caption={dailyCaption}
            />
            <ArcGauge
              label="Max Drawdown (peak-to-valley)"
              valuePct={maxDd}
              thresholdPct={maxThreshold}
              ratio={maxRatio}
              tone={riskTone(maxRatio)}
              basis={maxBasis}
              caption={maxCaption}
            />
            <ArcGauge
              label={tr('Usage marge')}
              valuePct={marginUsage}
              thresholdPct={marginThreshold}
              ratio={marginRatio}
              tone={riskTone(marginRatio)}
              basis={account ? tf('Utilisée {used} · libre {free}', { used: fmtEq(account.margin_used_raw), free: fmtEq(account.margin_free_raw) }) : undefined}
              caption={
                marginThreshold && marginUsage !== null
                  ? marginUsage >= marginThreshold
                    ? tr('Usage de marge au-dessus du seuil maximal.')
                    : tf('Marge restante : {m} pts de % avant le plafond.', { m: (marginThreshold - marginUsage).toFixed(2) })
                  : tr('Seuil ou métrique indisponible.')
              }
            />
          </div>

          <div className="rounded-lg border border-line bg-panel/60 p-3 space-y-3" data-testid="risk-dual-guard">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-2 min-w-0">
                <ShieldCheck className={cn('w-4 h-4 shrink-0', botGuardEnabled ? 'text-ok' : 'text-dim')} />
                <div className="text-[10px] font-semibold uppercase tracking-wider text-dim">
                  {tf('Garde-fou à deux niveaux — bot (magic {magic}) + compte', { magic: config?.magic_number ?? '—' })}
                </div>
              </div>
              <span
                className={cn(
                  'chip font-mono',
                  botGuardEnabled ? 'text-ok bg-ok/10 border-ok/25' : 'text-dim bg-white/[0.04] border-line'
                )}
              >
                {botGuardEnabled ? tr('BOT GUARD ACTIF') : tr('BOT GUARD DÉSACTIVÉ')}
              </span>
            </div>

            {botGuardEnabled ? (
              <>
                <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
                  <ArcGauge
                    label={tr('Perte journalière BOT')}
                    valuePct={botDailyLoss}
                    thresholdPct={botDailyThreshold}
                    ratio={botDailyRatio}
                    tone={riskTone(botDailyRatio)}
                    basis={
                      account
                        ? tf('PnL bot jour {pnl} {cur}', { pnl: formatSigned(account.bot_pnl_today_raw ?? 0), cur: currency })
                        : undefined
                    }
                    caption={
                      botDailyLoss === null
                        ? tr('Métrique bot indisponible.')
                        : botDailyThreshold !== null && botDailyLoss >= botDailyThreshold
                          ? tr('Seuil bot atteint — pause du bot, réarmement auto au rollover UTC.')
                          : tf('Réalisé (closing deals magic {magic}) + flottant des positions bot depuis 00:00 UTC.', { magic: config?.magic_number ?? '—' })
                    }
                  />
                  <ArcGauge
                    label={tr('Drawdown BOT (pic intraday)')}
                    valuePct={botDrawdown}
                    thresholdPct={botDrawdownThreshold}
                    ratio={botDrawdownRatio}
                    tone={riskTone(botDrawdownRatio)}
                    basis={
                      account
                        ? tf('PnL bot jour {pnl} {cur}', { pnl: formatSigned(account.bot_pnl_today_raw ?? 0), cur: currency })
                        : undefined
                    }
                    caption={
                      botDrawdown === null
                        ? tr('Métrique bot indisponible.')
                        : botDrawdownThreshold !== null && botDrawdown >= botDrawdownThreshold
                          ? tr('Seuil bot atteint — pause du bot, réarmement auto au rollover UTC.')
                          : tr('Baisse du PnL bot depuis son meilleur niveau intraday (relatif au capital de référence).')
                    }
                  />
                  <div className="rounded-lg border border-line bg-panel/70 p-3 flex flex-col min-w-0">
                    <div className="self-start text-[10px] font-semibold uppercase tracking-wider text-dim">
                      {tr('SL consécutifs BOT')}
                    </div>
                    <div className="flex-1 flex flex-col items-center justify-center py-2">
                      <div className={cn('font-mono text-[34px] font-semibold tabular-nums leading-none', TONE_TEXT[botConsecutiveTone])}>
                        {botConsecutive !== null ? botConsecutive : '—'}
                        <span className="text-[18px] text-mut">
                          {' '}
                          / {botConsecutiveThreshold !== null && botConsecutiveThreshold > 0 ? botConsecutiveThreshold : '—'}
                        </span>
                      </div>
                      <div className={cn('mt-2 text-[10px] font-mono', TONE_TEXT[botConsecutiveTone])}>
                        {botConsecutiveRatio !== null
                          ? botConsecutiveRatio >= 1
                            ? tr('Seuil atteint')
                            : tf('{p}% du seuil', { p: (botConsecutiveRatio * 100).toFixed(0) })
                          : botConsecutiveThreshold === 0
                            ? tr('Coupe-circuit désactivé')
                            : '—'}
                      </div>
                    </div>
                    <p className="mt-1 text-[10.5px] text-mut text-center leading-snug">
                      {tf('Série de trades clôturés perdants la plus récente du bot (magic {magic}).', { magic: config?.magic_number ?? '—' })}
                    </p>
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                  <div
                    className={cn(
                      'rounded-md border px-2.5 py-2',
                      marginKillTone === 'bad'
                        ? 'border-bad/35 bg-bad/[0.06]'
                        : marginKillTone === 'warn'
                          ? 'border-warn/30 bg-warn/[0.05]'
                          : 'border-line bg-panel/50'
                    )}
                    title={tr('Niveau de marge du compte = équité / marge utilisée. Sous le seuil : pause du bot + alerte, sans toucher aux positions. Pas de réarmement au rollover.')}
                  >
                    <div className="text-[9.5px] uppercase tracking-wider text-dim">{tr('Garde-fou compte — niveau de marge')}</div>
                    <div className="mt-0.5 flex items-baseline gap-2">
                      <span className={cn('font-mono text-sm font-semibold tabular-nums', TONE_TEXT[marginKillTone])}>
                        {marginLevel !== null ? `${marginLevel.toFixed(0)} %` : '—'}
                      </span>
                      <span className="text-[10px] font-mono text-mut">
                        {marginKillActive ? tf('seuil < {v} %', { v: marginKillThreshold }) : tr('seuil désactivé (0)')}
                      </span>
                    </div>
                  </div>
                  <div
                    className={cn(
                      'rounded-md border px-2.5 py-2',
                      equityDropKillTone === 'bad'
                        ? 'border-bad/35 bg-bad/[0.06]'
                        : equityDropKillTone === 'warn'
                          ? 'border-warn/30 bg-warn/[0.05]'
                          : 'border-line bg-panel/50'
                    )}
                    title={tr("Baisse de l'équité totale du compte (positions manuelles incluses) depuis l'équité de début de journée UTC. Au seuil : pause du bot + alerte, sans toucher aux positions. Pas de réarmement au rollover.")}
                  >
                    <div className="text-[9.5px] uppercase tracking-wider text-dim">{tr('Garde-fou compte — baisse équité totale')}</div>
                    <div className="mt-0.5 flex items-baseline gap-2">
                      <span className={cn('font-mono text-sm font-semibold tabular-nums', TONE_TEXT[equityDropKillTone])}>
                        {dailyDd !== null ? `${dailyDd.toFixed(2)} %` : '—'}
                      </span>
                      <span className="text-[10px] font-mono text-mut">
                        {equityDropKillActive ? tf('seuil ≥ {v} %', { v: equityDropKillThreshold }) : tr('seuil désactivé (0)')}
                      </span>
                    </div>
                  </div>
                </div>
                <p className="text-[10.5px] text-mut leading-relaxed">
                  {tf('Le garde-fou bot surveille uniquement le bot (magic {magic}) : les positions manuelles n’entrent pas dans son PnL et ne peuvent pas le déclencher. Le garde-fou compte surveille l’équité totale (positions manuelles incluses) ; s’il déclenche, le bot est mis en pause avec alerte, les positions ne sont pas touchées et il', { magic: config?.magic_number ?? '—' })}{' '}
                  <span className="text-txt">{tr('ne se réarme pas au rollover UTC')}</span> {tr('(réinitialisation explicite requise).')}
                </p>
              </>
            ) : (
              <p className="text-[10.5px] text-mut leading-relaxed">
                <span className="font-mono text-txt">RISK_BOT_GUARD_ENABLED=false</span>{' '}
                {tr(' : comportement historique conservé — RiskGuard évalue Daily DD et Max DD sur l’équité totale du compte (jauges ci-dessus). Les seuils bot et compte ci-dessous ne sont pas armés.')}
              </p>
            )}
          </div>

          <div className="rounded-lg border border-line bg-panel/60 p-3 space-y-2.5" data-testid="risk-bases">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-dim">{tr('Bases de calcul & ordre de déclenchement')}</div>
              <span className="text-[9.5px] font-mono text-dim">{tr('RiskGuard évalue les deux seuils à chaque boucle (~15 s)')}</span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <div className="rounded-md border border-line bg-panel/50 px-2.5 py-2 min-w-0" title={tr("Ancre du Daily DD : la baisse est calculée depuis l'équité de début de journée (UTC)")}>
                <div className="text-[9.5px] uppercase tracking-wider text-dim">{tr('Départ de journée (UTC)')}</div>
                <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-txt truncate">{fmtEq(bases.dayStartEquity)}</div>
                <div className="text-[9.5px] text-mut">{tr('Base du Daily DD')}</div>
              </div>
              <div className="rounded-md border border-line bg-panel/50 px-2.5 py-2 min-w-0" title={tr("Ancre du Max DD : la baisse est calculée depuis le pic d'équité atteint dans la journée")}>
                <div className="text-[9.5px] uppercase tracking-wider text-dim">{tr("Pic d'équité intrajour")}</div>
                <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-txt truncate">{fmtEq(bases.peakEquity)}</div>
                <div className="text-[9.5px] text-mut">{tr('Base du Max DD (peak-to-valley)')}</div>
              </div>
              <div className="rounded-md border border-line bg-panel/50 px-2.5 py-2 min-w-0" title={tr('Équité réelle du compte et PnL depuis le départ de journée')}>
                <div className="text-[9.5px] uppercase tracking-wider text-dim">{tr('Équité actuelle')}</div>
                <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-txt truncate">{fmtEq(bases.equity)}</div>
                <div className={cn('text-[9.5px] font-mono', bases.dailyPnlRaw !== null && bases.dailyPnlRaw > 0 ? 'text-ok' : bases.dailyPnlRaw !== null && bases.dailyPnlRaw < 0 ? 'text-bad' : 'text-mut')}>
                  {tr('PnL jour')} {bases.dailyPnlRaw !== null ? `${formatSigned(bases.dailyPnlRaw)} ${currency}` : '—'}
                </div>
              </div>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[10px] font-mono">
              <div className="rounded-md border border-line/70 px-2.5 py-1.5 text-mut">
                <span className="text-txt font-semibold">Daily DD</span> : {tr('déclenche à')} {fmtEq(bases.dailyTriggerEquity)}
                {bases.dailyEquityCushion !== null ? ` · ${tf('coussin {v} {cur}', { v: bases.dailyEquityCushion.toFixed(2), cur: currency })}` : ''}
              </div>
              <div className="rounded-md border border-line/70 px-2.5 py-1.5 text-mut">
                <span className="text-txt font-semibold">Max DD</span> : {tr('déclenche à')} {fmtEq(bases.maxTriggerEquity)}
                {bases.maxEquityCushion !== null ? ` · ${tf('coussin {v} {cur}', { v: bases.maxEquityCushion.toFixed(2), cur: currency })}` : ''}
              </div>
            </div>
            <p className="text-[10.5px] text-mut leading-relaxed">
              {tr("Les deux jauges n'ont pas la même base :")} <span className="text-txt">{tr("Daily DD = baisse depuis l'équité de début de journée")}</span> ;{' '}
              <span className="text-txt">{tr("Max DD = baisse depuis le pic d'équité intrajournalier")}</span>{tr(". Tant que l'équité reste au-dessus du départ de journée, Daily DD reste à 0,00 % même si Max DD monte lors d'une correction depuis le pic.")}
            </p>
            {triggerOrderNote && (
              <p
                className={cn(
                  'rounded-md border px-2.5 py-2 text-[10.5px] leading-relaxed',
                  bases.triggerOrder === 'max' ? 'border-warn/30 bg-warn/[0.07] text-warn' : 'border-acc/25 bg-acc/[0.05] text-mut'
                )}
              >
                {triggerOrderNote}
              </p>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-2">
            <div className={cn('rounded-lg border p-2.5', killActive ? 'border-bad/35 bg-bad/[0.06]' : 'border-line bg-panel/60')}>
              <div className="text-[9.5px] uppercase tracking-wider text-dim">{tr('État RiskGuard')}</div>
              <div className="mt-1 flex items-center gap-1.5">
                {killActive ? <ShieldAlert className="w-4 h-4 text-bad" /> : <ShieldCheck className="w-4 h-4 text-ok" />}
                <span className={cn('text-xs font-semibold', killActive ? 'text-bad' : 'text-ok')}>
                  {killActive ? tr('Kill-switch déclenché') : riskGuardActive ? tr('Surveillance active') : tr('Agent non détecté')}
                </span>
              </div>
              <div className="mt-1 text-[10px] text-mut">
                {killActive
                  ? killReasonLabel
                    ? tf('Motif : {label} ({code})', { label: killReasonLabel, code: killReason })
                    : tr('Motif détaillé dans les logs')
                  : riskGuardActive
                    ? tr('Boucle RiskGuard ~15 s (active_agents)')
                    : tr('RiskGuard absent de active_agents')}
              </div>
            </div>
            <div className="rounded-lg border border-line bg-panel/60 p-2.5">
              <div className="text-[9.5px] uppercase tracking-wider text-dim">{tr('Dernier déclenchement')}</div>
              <div className="mt-1 text-[11px] font-mono text-txt">
                {lastRiskLog ? `${formatUtcTime(lastRiskLog.timestamp)} UTC` : tr('Aucun dans le flux')}
              </div>
              <div className="mt-1 text-[10px] text-mut font-mono truncate" title={lastRiskLog?.message}>
                {lastRiskLog ? lastRiskLog.message : tr('Logs bot.log non chargés ou aucun événement')}
              </div>
              {lastKillReasonLabel && (
                <div className="mt-1 text-[10px] text-warn truncate" title={lastKillReasonLabel}>
                  {tr('Motif :')} {lastKillReasonLabel}
                </div>
              )}
            </div>
            <div className="rounded-lg border border-line bg-panel/60 p-2.5">
              <div className="text-[9.5px] uppercase tracking-wider text-dim">{tr('Agents actifs')}</div>
              <div className="mt-1 flex flex-wrap gap-1">
                {(health?.active_agents?.length ?? 0) === 0 && <span className="text-[10px] text-dim">—</span>}
                {health?.active_agents?.map((a) => (
                  <span key={a} className="chip font-mono text-[10px] text-mut">
                    {a}
                  </span>
                ))}
              </div>
            </div>
            <div className="rounded-lg border border-line bg-panel/60 p-2.5">
              <div className="text-[9.5px] uppercase tracking-wider text-dim">{tr('Ancrages / équité')}</div>
              <div className="mt-1 text-[10.5px] font-mono text-txt">
                {tr('Equity')} {account ? `${account.equity_raw.toFixed(2)} ${account.currency}` : '—'}
              </div>
              <div className="mt-0.5 text-[10px] font-mono text-mut">
                {tf('Départ {day} · Pic {peak}', { day: fmtEq(bases.dayStartEquity), peak: fmtEq(bases.peakEquity) })}
              </div>
              <div className="mt-0.5 text-[10px] font-mono text-mut">
                {tr('PnL jour')} {account ? `${account.daily_pnl_raw >= 0 ? '+' : ''}${account.daily_pnl_raw.toFixed(2)} ${account.currency}` : '—'}
              </div>
            </div>
          </div>
      </CollapsibleSection>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3 items-start">
        <CollapsibleSection
          id="risk-thresholds"
          icon={Lock}
          title={tr('Seuils configurés (lecture seule)')}
          defaultOpen={false}
          badge={<span className="text-[10px] font-mono text-mut">{config ? tr('6+ seuils') : '—'}</span>}
          meta={
            <span className="text-[10px] text-dim inline-flex items-center gap-1">
              <Lock className="w-3 h-3" /> source .env
            </span>
          }
          bodyClassName="p-3 space-y-2"
        >
            <div className="rounded-lg border border-line bg-panel/50 overflow-hidden">
              <ThresholdRow label="Max Drawdown (MAX_DRAWDOWN_PCT)" value={config ? `${config.max_drawdown_pct.toFixed(1)} %` : '—'} hint={tr("Seuil peak-to-valley surveillé par RiskGuard : baisse depuis le pic d'équité intrajournalier (voir Bases de calcul)")} />
              <ThresholdRow label="Max Daily Loss (MAX_DAILY_LOSS_PCT)" value={config ? `${config.max_daily_loss_pct.toFixed(1)} %` : '—'} hint={tr("Perte journalière max mesurée depuis l'équité de début de journée UTC (doit rester < drawdown max) ; arrêt des entrées jusqu'au prochain jour UTC")} />
              <ThresholdRow
                label="Max Spread (MAX_SPREAD_POINTS)"
                value={
                  config
                    ? `${config.max_spread_points} pts${config.max_spread_points_metals != null ? ` · ${tr('métaux')} ${config.max_spread_points_metals}` : ''}${config.max_spread_points_crypto != null ? ` · ${tr('crypto')} ${config.max_spread_points_crypto}` : ''}`
                    : '—'
                }
                hint={tr('Filtre de rejet des spreads')}
              />
              <ThresholdRow label="ML Confidence Threshold" value={config ? `${(config.ml_confidence_threshold * 100).toFixed(0)} % (${config.ml_confidence_threshold})` : '—'} />
              <ThresholdRow label={tr('Usage marge max')} value={config ? `${config.max_margin_usage_pct.toFixed(1)} %` : '—'} />
              <ThresholdRow label={tr('Risque par trade')} value={config ? `${config.risk_per_trade_pct.toFixed(2)} %` : '—'} />
            </div>
            <div className="rounded-lg border border-line bg-panel/50 overflow-hidden">
              <ThresholdRow
                label={tr('Garde-fou bot (RISK_BOT_GUARD_ENABLED)')}
                value={config ? (config.risk_bot_guard_enabled ? tr('activé') : tr('désactivé (historique)')) : '—'}
                hint={tr("Active le garde-fou par bot (magic_number) et le garde-fou catastrophique compte ; remplace les seuils historiques sur l'équité totale.")}
              />
              <ThresholdRow
                label={tr('Bot — perte journalière max')}
                value={config?.risk_bot_max_daily_loss_pct != null ? `${config.risk_bot_max_daily_loss_pct.toFixed(1)} %` : '—'}
                hint={tr('RISK_BOT_MAX_DAILY_LOSS_PCT : PnL bot réalisé (closing deals) + flottant des positions bot depuis 00:00 UTC vs equity de début de journée.')}
              />
              <ThresholdRow
                label={tr('Bot — drawdown max depuis pic intraday')}
                value={config?.risk_bot_max_drawdown_pct != null ? `${config.risk_bot_max_drawdown_pct.toFixed(1)} %` : '—'}
                hint={tr('RISK_BOT_MAX_DRAWDOWN_PCT : baisse du PnL bot depuis son meilleur niveau intraday.')}
              />
              <ThresholdRow
                label={tr('Bot — SL consécutifs max')}
                value={
                  config?.risk_bot_max_consecutive_losses != null
                    ? config.risk_bot_max_consecutive_losses > 0
                      ? `${config.risk_bot_max_consecutive_losses}`
                      : tr('désactivé (0)')
                    : '—'
                }
                hint={tr('RISK_BOT_MAX_CONSECUTIVE_LOSSES : compteur de SL du bot — chaque trade perdant +1, chaque trade gagnant -1 (plancher 0). Sous le seuil, le trading reste permis ; au seuil, les nouvelles entrées sont gelées sans kill-switch jusqu’à ce qu’un trade gagnant ramène le compteur sous le seuil (ou au changement de journée UTC). Réinitialiser le kill-switch remet aussi le compteur à zéro.')}
              />
              <ThresholdRow
                label={tr('Compte — niveau de marge min')}
                value={
                  config?.account_kill_margin_level_pct != null
                    ? config.account_kill_margin_level_pct > 0
                      ? `< ${config.account_kill_margin_level_pct.toFixed(0)} %`
                      : tr('désactivé (0)')
                    : '—'
                }
                hint={tr('ACCOUNT_KILL_MARGIN_LEVEL_PCT : equity / marge utilisée sous ce niveau → pause du bot + alerte (pas de réarmement auto).')}
              />
              <ThresholdRow
                label={tr('Compte — baisse équité totale max')}
                value={
                  config?.account_kill_equity_drop_pct != null
                    ? config.account_kill_equity_drop_pct > 0
                      ? `≥ ${config.account_kill_equity_drop_pct.toFixed(0)} %`
                      : tr('désactivé (0)')
                    : '—'
                }
                hint={tr("ACCOUNT_KILL_EQUITY_DROP_PCT : baisse de l'équité totale (positions manuelles incluses) depuis le début de journée UTC → pause du bot + alerte (pas de réarmement auto).")}
              />
            </div>
            <div className="rounded-lg border border-line bg-panel/50 overflow-hidden">
              <ThresholdRow label={tr('Positions max (total / par symbole)')} value={config ? `${config.max_open_positions}${config.max_open_positions_auto ? tr(' (auto 3 × symboles)') : ''} / ${config.max_positions_per_symbol}` : '—'} />
              <ThresholdRow label={tr('Lots max (total / réel cent)')} value={config ? `${config.max_total_lots} / ${config.real_cent_max_lot}` : '—'} />
              <ThresholdRow label="Engine / Timeframe" value={config ? `${config.signal_engine_mode ?? '—'} · ${config.timeframe}` : '—'} />
              <ThresholdRow label={tr('Profil SL/TP')} value={config ? `${config.sl_tp_profile} (${config.stop_loss_points}/${config.take_profit_points} pts)` : '—'} />
              <ThresholdRow
                label={tr("Drapeaux d'exécution")}
                value={
                  config
                    ? `dry_run=${String(config.dry_run)} · real_cent=${String(config.allow_real_cent_trading)} · live=${String(config.allow_live_trading)}`
                    : '—'
                }
              />
            </div>
            <p className="text-[10px] text-dim leading-relaxed">
              {tr("L'édition des seuils depuis le dashboard a été retirée volontairement : les valeurs proviennent de")} <span className="font-mono">.env</span>{' '}
              {tr("et une écriture via l'API créait un")} <span className="font-mono">runtime_config.json</span> {tr("susceptible de diverger du fichier d'environnement.")}
            </p>
        </CollapsibleSection>

        <CollapsibleSection
          id="risk-history"
          icon={History}
          title={tr('Historique des déclenchements RiskGuard')}
          defaultOpen={false}
          badge={<span className="text-[10px] font-mono text-mut">{triggers.length}</span>}
        >
          <div className="max-h-[420px] overflow-y-auto scrollbar-thin">
            {triggers.length === 0 && (
              <div className="p-4 text-center text-[11px] text-dim">
                {tr('Aucun déclenchement RiskGuard dans les logs chargés.')}
                <div className="mt-1 text-[10px]">{tr("L'historique est dérivé des lignes RISK/WARN/ERROR du flux de logs (bot.log).")}</div>
              </div>
            )}
            <ul className="divide-y divide-line/60">
              {triggers.map((l, i) => {
                const style = LEVEL_STYLES[l.level] ?? LEVEL_STYLES.INFO;
                return (
                  <li key={`${l.timestamp}-${i}`} className="px-3 py-2 hover:bg-white/[0.02]">
                    <div className="flex items-center gap-2 text-[10px] font-mono">
                      <span className={cn('px-1.5 py-0.5 rounded text-[9px] font-bold', style.bg, style.text)}>{l.level}</span>
                      <span className="text-txt">{formatUtcDateTime(l.timestamp)}</span>
                      <span className="text-dim">· {l.source}</span>
                    </div>
                    <div className="mt-1 text-[11px] text-txt/90 break-words">{l.message}</div>
                  </li>
                );
              })}
            </ul>
          </div>
        </CollapsibleSection>
      </div>

      <div className="flex items-center gap-2 text-[10px] text-dim px-1">
        <Gauge className="w-3.5 h-3.5 shrink-0" />
        <span>
          {tr("Daily DD = perte depuis l'équité de début de journée (ancrage")}{' '}
          <span className="font-mono text-mut">day_start_equity</span>{tr(') →')}{' '}
          <span className="font-mono text-mut">MAX_DAILY_LOSS_PCT</span>{' '}
          {tr('; Max DD = peak-to-valley depuis le pic intrajournalier →')}{' '}
          <span className="font-mono text-mut">MAX_DRAWDOWN_PCT</span>{' '}
          {tr('; Marge →')} <span className="font-mono text-mut">max_margin_usage_pct</span>.{' '}
          {tr("Un seuil de perte ou de drawdown atteint ou dépassé passe la jauge en rouge et déclenche le kill-switch via RiskGuard. Quand le garde-fou bot est actif, les seuils historiques sont remplacés par le garde-fou bot (perte journalière, drawdown — réarmement auto au rollover UTC ; SL consécutifs : compteur déductible par les trades gagnants, gel des nouvelles entrées sans kill-switch levé dès que le compteur repasse sous le seuil) et le garde-fou catastrophique compte (marge < seuil ou baisse d’équité ≥ seuil — réarmement manuel uniquement). Réinitialiser le kill-switch (ou les compteurs de risque) remet aussi le compteur de SL consécutifs à zéro.")}
        </span>
      </div>
      {resetOpen && <ResetRiskModal onClose={() => setResetOpen(false)} />}
      {consecResetOpen && <ResetConsecutiveLossesModal onClose={() => setConsecResetOpen(false)} />}
    </div>
  );
}
