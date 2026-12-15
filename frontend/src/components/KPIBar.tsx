import { useTelemetryStore } from '@/store/useTelemetryStore';
import { TrendingUp, TrendingDown, Target, Brain, Shield, AlertTriangle } from 'lucide-react';

const KPI_ITEM_STYLE = 'flex flex-col min-w-0 px-3 py-2.5 rounded-lg bg-card border border-line';

export function KPIBar() {
  const account = useTelemetryStore((s) => s.account);
  const health = useTelemetryStore((s) => s.health);
  const config = useTelemetryStore((s) => s.config);

  if (!account || !health) return null;

  const dryRun = config?.dry_run ?? true;
  const killSwitchActive = health.bot_state === 'KILL_SWITCH_ACTIVE';

  const dailyDrawdownPct = account.daily_drawdown_pct;
  const maxDailyLossPct = config?.max_daily_loss_pct || 2.0;
  const drawdownRatio = Math.min(dailyDrawdownPct / maxDailyLossPct, 1);

  const kpis = [
    {
      label: 'Balance',
      raw: `${account.balance_raw.toLocaleString()} ${account.currency}`,
      standard: `$${account.balance_standard.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
      icon: Target,
      color: 'text-txt',
    },
    {
      label: 'Equity',
      raw: `${account.equity_raw.toLocaleString()} ${account.currency}`,
      standard: `$${account.equity_standard.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
      icon: TrendingUp,
      color: account.equity_raw >= account.balance_raw ? 'text-ok' : 'text-bad',
    },
    {
      label: 'Floating PnL',
      raw: `${account.floating_pnl_raw >= 0 ? '+' : ''}${account.floating_pnl_raw.toLocaleString()} ${account.currency}`,
      standard: `${account.floating_pnl_standard >= 0 ? '+' : ''}$${account.floating_pnl_standard.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
      icon: TrendingUp,
      color: account.floating_pnl_raw >= 0 ? 'text-ok' : 'text-bad',
    },
    {
      label: 'Daily PnL',
      raw: `${account.daily_pnl_raw >= 0 ? '+' : ''}${account.daily_pnl_raw.toLocaleString()} ${account.currency}`,
      standard: `${account.daily_pnl_standard >= 0 ? '+' : ''}$${account.daily_pnl_standard.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
      icon: TrendingUp,
      color: account.daily_pnl_raw >= 0 ? 'text-ok' : 'text-bad',
    },
    {
      label: 'Free Margin',
      raw: `${account.margin_free_raw.toLocaleString()} ${account.currency}`,
      standard: `$${(account.margin_free_raw / account.cent_scale).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
      icon: Shield,
      color: 'text-txt',
    },
    {
      label: 'Used Margin',
      raw: `${account.margin_used_raw.toLocaleString()} ${account.currency}`,
      standard: `$${account.margin_used_standard.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
      icon: Target,
      color: 'text-txt',
    },
    {
      label: 'Drawdown',
      raw: `${account.daily_drawdown_pct.toFixed(2)}%`,
      standard: `Max: ${maxDailyLossPct.toFixed(1)}%`,
      icon: TrendingDown,
      color: dailyDrawdownPct >= maxDailyLossPct * 0.8 ? 'text-bad' : dailyDrawdownPct >= maxDailyLossPct * 0.5 ? 'text-warn' : 'text-ok',
    },
    {
      label: 'Max DD',
      raw: `${account.max_drawdown_pct.toFixed(2)}%`,
      standard: 'Peak to Valley',
      icon: TrendingDown,
      color: 'text-mut',
    },
    {
      label: 'ML Confidence',
      raw: `${Math.round((config?.ml_confidence_threshold ?? 0.62) * 100)}% seuil`,
      standard: health.active_agents.includes('RiskGuard') ? 'RiskGuard actif' : 'RiskGuard inactif',
      icon: Brain,
      color: 'text-acc',
    },
    {
      label: 'Mode',
      raw: dryRun ? 'DRY_RUN' : 'LIVE',
      standard: dryRun ? 'Aucun ordre réel' : 'Ordres réels autorisés',
      icon: Shield,
      color: dryRun ? 'text-ok' : 'text-bad',
    },
    {
      label: 'Kill Switch',
      raw: killSwitchActive ? 'ACTIF' : 'INACTIF',
      standard: killSwitchActive ? 'Trading arrêté' : 'Trading autorisé',
      icon: AlertTriangle,
      color: killSwitchActive ? 'text-bad' : 'text-ok',
    },
  ];

  return (
    <div className="shrink-0 grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2 p-4 border-b border-line bg-card/50">
      {kpis.map((kpi, i) => (
        <div key={i} className={KPI_ITEM_STYLE}>
          <div className="flex items-center gap-1.5 text-xs text-mut mb-1">
            <kpi.icon className={`w-3 h-3 ${kpi.color}`} />
            <span className="font-medium">{kpi.label}</span>
          </div>
          <div className={`font-mono text-base lg:text-lg font-semibold truncate ${kpi.color}`}>{kpi.raw}</div>
          <div className="font-mono text-xs text-mut">{kpi.standard}</div>
        </div>
      ))}

      <div className="col-span-2 md:col-span-4 lg:col-span-8 mt-2">
        <div className="flex items-center gap-2 text-xs text-mut mb-1">
          <Shield className="w-3 h-3 text-warn" />
          <span className="font-medium">Daily Drawdown Gauge</span>
          <span className="flex-1" />
          <span className={`font-mono ${dailyDrawdownPct >= maxDailyLossPct * 0.8 ? 'text-bad' : 'text-warn'}`}>
            {dailyDrawdownPct.toFixed(2)}% / {maxDailyLossPct.toFixed(1)}%
          </span>
        </div>
        <div className="h-2 bg-line rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full transition-all duration-300 ${drawdownRatio > 0.8 ? 'bg-bad' : drawdownRatio > 0.5 ? 'bg-warn' : 'bg-ok'}`}
            style={{ width: `${drawdownRatio * 100}%` }}
          />
        </div>
        <div className="flex justify-between text-xs text-mut mt-1">
          <span>0%</span>
          <span>50%</span>
          <span>80%</span>
          <span>100%</span>
        </div>
      </div>
    </div>
  );
}