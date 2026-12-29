import { useMemo } from 'react';
import { Gauge, History, Lock, ShieldAlert, ShieldCheck } from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { LEVEL_STYLES, cn, formatUtcDateTime, formatUtcTime } from '@/lib/format';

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
}: {
  label: string;
  valuePct: number | null;
  thresholdPct: number | null;
  ratio: number | null;
  tone: Tone;
  caption: string;
}) {
  const fill = ratio === null ? 0 : Math.min(Math.max(ratio, 0), 1) * 100;
  return (
    <div className="rounded-lg border border-line bg-panel/70 p-3 flex flex-col items-center">
      <div className="self-start text-[10px] font-semibold uppercase tracking-wider text-dim">{label}</div>
      <div className="relative w-[210px] max-w-full h-[138px] mt-1">
        <svg viewBox="0 0 180 122" className="w-full h-full">
          <path d="M 29.4 55 A 70 70 0 1 1 150.6 55" fill="none" stroke="rgba(255,255,255,0.07)" strokeWidth="11" strokeLinecap="round" pathLength={100} />
          <path
            d="M 29.4 55 A 70 70 0 1 1 150.6 55"
            fill="none"
            stroke={TONE_STROKE[tone]}
            strokeWidth="11"
            strokeLinecap="round"
            pathLength={100}
            strokeDasharray={`${fill} 100`}
            style={{ transition: 'stroke-dasharray 300ms ease, stroke 200ms ease' }}
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-end pb-2.5">
          <div className={cn('font-mono text-[26px] font-semibold tabular-nums leading-none', TONE_TEXT[tone])}>
            {valuePct !== null ? `${valuePct.toFixed(2)}%` : '—'}
          </div>
          <div className="mt-1.5 text-[10px] font-mono text-mut">
            Seuil <span className="text-txt">{thresholdPct !== null ? `${thresholdPct.toFixed(1)}%` : '—'}</span>
          </div>
          {ratio !== null && (
            <div className={cn('mt-0.5 text-[9.5px] font-mono', TONE_TEXT[tone])}>
              {Math.min(Math.max(ratio, 0), 1) * 100 >= 99.5 ? 'Seuil atteint' : `${(ratio * 100).toFixed(0)}% du seuil`}
            </div>
          )}
        </div>
      </div>
      <p className="mt-1 text-[10.5px] text-mut text-center leading-snug">{caption}</p>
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

  const dailyDd = account?.daily_drawdown_pct ?? null;
  const maxDd = account?.max_drawdown_pct ?? null;
  const dailyThreshold = config?.max_daily_loss_pct ?? null;
  const maxThreshold = config?.max_drawdown_pct ?? null;
  const marginUsage = account?.margin_usage_pct ?? null;
  const marginThreshold = config?.max_margin_usage_pct ?? null;

  const dailyRatio = dailyDd !== null && dailyThreshold && dailyThreshold > 0 ? dailyDd / dailyThreshold : null;
  const maxRatio = maxDd !== null && maxThreshold && maxThreshold > 0 ? maxDd / maxThreshold : null;
  const marginRatio = marginUsage !== null && marginThreshold && marginThreshold > 0 ? marginUsage / marginThreshold : null;

  const killActive = health?.bot_state === 'KILL_SWITCH_ACTIVE';

  const triggers = useMemo(() => {
    return logs
      .filter(
        (l) =>
          (l.level === 'RISK' || l.level === 'WARN' || l.level === 'ERROR') &&
          /kill[- ]switch|max_daily_loss|max_drawdown/i.test(l.message) &&
          !/health: kill_switch active/i.test(l.message)
      )
      .slice(0, 50);
  }, [logs]);

  const lastRiskLog = triggers[0] ?? null;
  const riskGuardActive = Boolean(health?.active_agents?.some((a) => /riskguard/i.test(a)));

  const dailyCaption =
    dailyThreshold && dailyDd !== null
      ? dailyDd >= dailyThreshold
        ? 'Seuil de perte journalière dépassé — RiskGuard déclenche le kill-switch.'
        : `Marge restante : ${(dailyThreshold - dailyDd).toFixed(2)} pts de % avant déclenchement.`
      : 'Seuil ou métrique indisponible.';

  const maxCaption =
    maxThreshold && maxDd !== null
      ? maxDd >= maxThreshold
        ? 'Drawdown max (peak-to-valley) au-dessus du seuil — RiskGuard déclenche le kill-switch.'
        : `Marge restante : ${(maxThreshold - maxDd).toFixed(2)} pts de % avant déclenchement.`
      : 'Seuil ou métrique indisponible.';

  return (
    <div className="h-full overflow-y-auto scrollbar-thin p-3 space-y-3">
      <div className="panel">
        <header className="panel-header">
          <div className="flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-acc" />
            <h1 className="text-xs font-semibold uppercase tracking-wider">Risk Management</h1>
          </div>
          <span className={cn('chip font-mono', killActive ? 'text-bad bg-bad/10 border-bad/30' : 'text-ok bg-ok/10 border-ok/25')}>
            <span className={cn('w-1.5 h-1.5 rounded-full', killActive ? 'bg-bad animate-dot-pulse' : 'bg-ok')} />
            {killActive ? 'KILL SWITCH ACTIF' : health?.bot_state ?? '—'}
          </span>
        </header>

        <div className="p-3 space-y-3">
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
            <ArcGauge
              label="Daily Drawdown"
              valuePct={dailyDd}
              thresholdPct={dailyThreshold}
              ratio={dailyRatio}
              tone={riskTone(dailyRatio)}
              caption={dailyCaption}
            />
            <ArcGauge
              label="Max Drawdown (peak-to-valley)"
              valuePct={maxDd}
              thresholdPct={maxThreshold}
              ratio={maxRatio}
              tone={riskTone(maxRatio)}
              caption={maxCaption}
            />
            <ArcGauge
              label="Usage marge"
              valuePct={marginUsage}
              thresholdPct={marginThreshold}
              ratio={marginRatio}
              tone={riskTone(marginRatio)}
              caption={
                marginThreshold && marginUsage !== null
                  ? marginUsage >= marginThreshold
                    ? 'Usage de marge au-dessus du seuil maximal.'
                    : `Marge restante : ${(marginThreshold - marginUsage).toFixed(2)} pts de % avant le plafond.`
                  : 'Seuil ou métrique indisponible.'
              }
            />
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-2">
            <div className={cn('rounded-lg border p-2.5', killActive ? 'border-bad/35 bg-bad/[0.06]' : 'border-line bg-panel/60')}>
              <div className="text-[9.5px] uppercase tracking-wider text-dim">État RiskGuard</div>
              <div className="mt-1 flex items-center gap-1.5">
                {killActive ? <ShieldAlert className="w-4 h-4 text-bad" /> : <ShieldCheck className="w-4 h-4 text-ok" />}
                <span className={cn('text-xs font-semibold', killActive ? 'text-bad' : 'text-ok')}>
                  {killActive ? 'Kill-switch déclenché' : riskGuardActive ? 'Surveillance active' : 'Agent non détecté'}
                </span>
              </div>
              <div className="mt-1 text-[10px] text-mut">
                {riskGuardActive ? 'Boucle RiskGuard ~15 s (active_agents)' : 'RiskGuard absent de active_agents'}
              </div>
            </div>
            <div className="rounded-lg border border-line bg-panel/60 p-2.5">
              <div className="text-[9.5px] uppercase tracking-wider text-dim">Dernier déclenchement</div>
              <div className="mt-1 text-[11px] font-mono text-txt">
                {lastRiskLog ? `${formatUtcTime(lastRiskLog.timestamp)} UTC` : 'Aucun dans le flux'}
              </div>
              <div className="mt-1 text-[10px] text-mut font-mono truncate" title={lastRiskLog?.message}>
                {lastRiskLog ? lastRiskLog.message : 'Logs bot.log non chargés ou aucun événement'}
              </div>
            </div>
            <div className="rounded-lg border border-line bg-panel/60 p-2.5">
              <div className="text-[9.5px] uppercase tracking-wider text-dim">Agents actifs</div>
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
              <div className="text-[9.5px] uppercase tracking-wider text-dim">Ancrages / équité</div>
              <div className="mt-1 text-[10.5px] font-mono text-txt">
                Equity {account ? `${account.equity_raw.toFixed(2)} ${account.currency}` : '—'}
              </div>
              <div className="mt-0.5 text-[10px] font-mono text-mut">
                PnL jour {account ? `${account.daily_pnl_raw >= 0 ? '+' : ''}${account.daily_pnl_raw.toFixed(2)} ${account.currency}` : '—'}
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
        <div className="panel">
          <header className="panel-header">
            <div className="flex items-center gap-2">
              <Lock className="w-4 h-4 text-mut" />
              <h2 className="text-xs font-semibold uppercase tracking-wider">Seuils configurés (lecture seule)</h2>
            </div>
            <span className="text-[10px] text-dim inline-flex items-center gap-1">
              <Lock className="w-3 h-3" /> source .env
            </span>
          </header>
          <div className="p-3 space-y-2">
            <div className="rounded-lg border border-line bg-panel/50 overflow-hidden">
              <ThresholdRow label="Max Drawdown (MAX_DRAWDOWN_PCT)" value={config ? `${config.max_drawdown_pct.toFixed(1)} %` : '—'} hint="Seuil peak-to-valley surveillé par RiskGuard" />
              <ThresholdRow label="Max Daily Loss (MAX_DAILY_LOSS_PCT)" value={config ? `${config.max_daily_loss_pct.toFixed(1)} %` : '—'} hint="Perte journalière maximale surveillée par RiskGuard" />
              <ThresholdRow
                label="Max Spread (MAX_SPREAD_POINTS)"
                value={
                  config
                    ? `${config.max_spread_points} pts${config.max_spread_points_metals != null ? ` · métaux ${config.max_spread_points_metals}` : ''}${config.max_spread_points_crypto != null ? ` · crypto ${config.max_spread_points_crypto}` : ''}`
                    : '—'
                }
                hint="Filtre de rejet des spreads"
              />
              <ThresholdRow label="ML Confidence Threshold" value={config ? `${(config.ml_confidence_threshold * 100).toFixed(0)} % (${config.ml_confidence_threshold})` : '—'} />
              <ThresholdRow label="Usage marge max" value={config ? `${config.max_margin_usage_pct.toFixed(1)} %` : '—'} />
              <ThresholdRow label="Risque par trade" value={config ? `${config.risk_per_trade_pct.toFixed(2)} %` : '—'} />
            </div>
            <div className="rounded-lg border border-line bg-panel/50 overflow-hidden">
              <ThresholdRow label="Positions max (total / par symbole)" value={config ? `${config.max_open_positions}${config.max_open_positions_auto ? ' (auto 3 × symboles)' : ''} / ${config.max_positions_per_symbol}` : '—'} />
              <ThresholdRow label="Lots max (total / réel cent)" value={config ? `${config.max_total_lots} / ${config.real_cent_max_lot}` : '—'} />
              <ThresholdRow label="Engine / Timeframe" value={config ? `${config.signal_engine_mode ?? '—'} · ${config.timeframe}` : '—'} />
              <ThresholdRow label="Profil SL/TP" value={config ? `${config.sl_tp_profile} (${config.stop_loss_points}/${config.take_profit_points} pts)` : '—'} />
              <ThresholdRow
                label="Drapeaux d'exécution"
                value={
                  config
                    ? `dry_run=${String(config.dry_run)} · real_cent=${String(config.allow_real_cent_trading)} · live=${String(config.allow_live_trading)}`
                    : '—'
                }
              />
            </div>
            <p className="text-[10px] text-dim leading-relaxed">
              L'édition des seuils depuis le dashboard a été retirée volontairement : les valeurs proviennent de <span className="font-mono">.env</span> et une
              écriture via l'API créait un <span className="font-mono">runtime_config.json</span> susceptible de diverger du fichier d'environnement.
            </p>
          </div>
        </div>

        <div className="panel">
          <header className="panel-header">
            <div className="flex items-center gap-2">
              <History className="w-4 h-4 text-acc" />
              <h2 className="text-xs font-semibold uppercase tracking-wider">Historique des déclenchements RiskGuard</h2>
            </div>
            <span className="text-[10px] font-mono text-mut">{triggers.length}</span>
          </header>
          <div className="max-h-[420px] overflow-y-auto scrollbar-thin">
            {triggers.length === 0 && (
              <div className="p-4 text-center text-[11px] text-dim">
                Aucun déclenchement RiskGuard dans les logs chargés.
                <div className="mt-1 text-[10px]">L'historique est dérivé des lignes RISK/WARN/ERROR du flux de logs (bot.log).</div>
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
        </div>
      </div>

      <div className="flex items-center gap-2 text-[10px] text-dim px-1">
        <Gauge className="w-3.5 h-3.5" />
        Les jauges comparent chaque métrique live au seuil configuré correspondant : Daily DD → MAX_DAILY_LOSS_PCT, Max DD (peak-to-valley) → MAX_DRAWDOWN_PCT,
        Marge → max_margin_usage_pct. Une jauge rouge indique un seuil atteint ou dépassé.
      </div>
    </div>
  );
}
