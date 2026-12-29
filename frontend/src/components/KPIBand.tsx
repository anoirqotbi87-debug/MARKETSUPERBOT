import type { ReactNode } from 'react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { useValueFlash } from '@/hooks/useValueFlash';
import { cn, formatNumber, formatSigned } from '@/lib/format';
import { computeRiskBases } from '@/lib/risk';

function ratioTone(ratio: number | null): { text: string; bar: string } {
  if (ratio === null) return { text: 'text-mut', bar: 'bg-dim' };
  if (ratio >= 0.85) return { text: 'text-bad', bar: 'bg-bad' };
  if (ratio >= 0.6) return { text: 'text-warn', bar: 'bg-warn' };
  return { text: 'text-ok', bar: 'bg-ok' };
}

function MicroBar({ ratio, barClass }: { ratio: number | null; barClass: string }) {
  const width = ratio === null ? 0 : Math.min(Math.max(ratio, 0), 1) * 100;
  return (
    <div className="h-1 w-full rounded-full bg-white/[0.06] overflow-hidden mt-1">
      <div className={cn('h-full rounded-full transition-all duration-300', barClass)} style={{ width: `${width}%` }} />
    </div>
  );
}

function Cell({ label, children, title }: { label: string; children: ReactNode; title?: string }) {
  return (
    <div className="flex-1 min-w-[150px] px-3 py-2 flex flex-col justify-center" title={title}>
      <div className="text-[9.5px] font-semibold uppercase tracking-[0.09em] text-dim leading-none whitespace-nowrap">{label}</div>
      <div className="mt-1.5 leading-none whitespace-nowrap">{children}</div>
    </div>
  );
}

function FlashValue({
  value,
  className,
  children,
}: {
  value: number | null | undefined;
  className?: string;
  children: ReactNode;
}) {
  const flash = useValueFlash(value);
  return (
    <span
      className={cn(
        'inline-block rounded px-1 -mx-1 font-mono text-[15px] font-semibold tabular-nums',
        className,
        flash === 'up' && 'animate-flash-up',
        flash === 'down' && 'animate-flash-down'
      )}
    >
      {children}
    </span>
  );
}

export function KPIBand() {
  const account = useTelemetryStore((s) => s.account);
  const config = useTelemetryStore((s) => s.config);

  const rawCur = account?.currency ?? '—';
  const stdCur = account
    ? account.currency === 'USC'
      ? 'USD'
      : account.currency.replace(/C$/, '')
    : 'USD';
  const isCent = Boolean(account && account.cent_scale > 1);
  const pnl = account?.floating_pnl_raw ?? 0;
  const daily = account?.daily_pnl_raw ?? 0;
  const pnlPct = account && account.balance_standard > 0 ? (account.floating_pnl_standard / account.balance_standard) * 100 : null;

  const maxDd = account?.max_drawdown_pct ?? 0;
  const maxDdThreshold = config?.max_drawdown_pct ?? null;
  const maxDdRatio = maxDdThreshold && maxDdThreshold > 0 ? maxDd / maxDdThreshold : null;
  const maxDdTone = ratioTone(maxDdRatio);

  const dailyDd = account?.daily_drawdown_pct ?? 0;
  const dailyThreshold = config?.max_daily_loss_pct ?? null;
  const dailyRatio = dailyThreshold && dailyThreshold > 0 ? dailyDd / dailyThreshold : null;
  const dailyTone = ratioTone(dailyRatio);
  const bases = computeRiskBases(account, config);
  const dailyAboveStart = Boolean(account && dailyDd === 0 && daily > 0);

  const marginUsage = account?.margin_usage_pct ?? 0;
  const maxMargin = config?.max_margin_usage_pct ?? null;
  const marginRatio = maxMargin && maxMargin > 0 ? marginUsage / maxMargin : null;
  const marginTone = ratioTone(marginRatio);

  const pnlCls = pnl > 0 ? 'text-ok' : pnl < 0 ? 'text-bad' : 'text-txt';
  const dailyCls = daily > 0 ? 'text-ok' : daily < 0 ? 'text-bad' : 'text-txt';

  return (
    <section
      className="shrink-0 flex items-stretch divide-x divide-line border-b border-line bg-card/55 overflow-x-auto scrollbar-none"
      aria-label="Indicateurs clés"
    >
      <Cell label="Balance" title={`Balance brute ${formatNumber(account?.balance_raw)} ${rawCur}${isCent ? ` · ${formatNumber(account?.balance_standard)} ${stdCur}` : ''}`}>
        <FlashValue value={account?.balance_raw} className="text-txt">
          {account ? formatNumber(account.balance_raw) : '—'}
          <span className="text-[10px] font-medium text-mut ml-1">{rawCur}</span>
        </FlashValue>
        <div className="mt-1 text-[10px] font-mono text-mut leading-none h-[10px]">
          {isCent ? `${formatNumber(account?.balance_standard)} ${stdCur}` : '\u00A0'}
        </div>
      </Cell>

      <Cell label="Equity" title={`Equity brute ${formatNumber(account?.equity_raw)} ${rawCur}`}>
        <FlashValue value={account?.equity_raw} className="text-txt">
          {account ? formatNumber(account.equity_raw) : '—'}
          <span className="text-[10px] font-medium text-mut ml-1">{rawCur}</span>
        </FlashValue>
        <div className="mt-1 text-[10px] font-mono text-mut leading-none h-[10px]">
          {isCent ? `${formatNumber(account?.equity_standard)} ${stdCur}` : '\u00A0'}
        </div>
      </Cell>

      <Cell label="PnL flottant" title="Profit/perte latent des positions ouvertes">
        <FlashValue value={account?.floating_pnl_raw} className={pnlCls}>
          {account ? `${formatSigned(account.floating_pnl_raw)}` : '—'}
          <span className="text-[10px] font-medium text-mut ml-1">{rawCur}</span>
        </FlashValue>
        <div className="mt-1 text-[10px] font-mono text-mut leading-none h-[10px] truncate">
          {account
            ? `${isCent ? `${formatSigned(account.floating_pnl_standard)} ${stdCur} · ` : ''}${pnlPct !== null ? `${formatSigned(pnlPct)}%` : '—'}`
            : '\u00A0'}
        </div>
      </Cell>

      <Cell label="PnL jour" title="Variation depuis l'ancrage de début de journée (day_start_equity)">
        <FlashValue value={account?.daily_pnl_raw} className={dailyCls}>
          {account ? `${formatSigned(account.daily_pnl_raw)}` : '—'}
          <span className="text-[10px] font-medium text-mut ml-1">{rawCur}</span>
        </FlashValue>
        <div className="mt-1 text-[10px] font-mono text-mut leading-none h-[10px]">
          {account && isCent ? `${formatSigned(account.daily_pnl_standard)} ${stdCur}` : '\u00A0'}
        </div>
      </Cell>

      <Cell
        label="Marge libre / utilisée"
        title={`Marge libre ${formatNumber(account?.margin_free_raw)} ${rawCur} · utilisée ${formatNumber(account?.margin_used_raw)} ${rawCur} · usage ${marginUsage.toFixed(1)}%${maxMargin !== null ? ` / max ${maxMargin.toFixed(1)}%` : ''}`}
      >
        <span className="font-mono text-[15px] font-semibold tabular-nums">
          {account ? formatNumber(account.margin_free_raw) : '—'}
          <span className="text-mut font-normal"> / </span>
          <span className="text-mut font-medium">{account ? formatNumber(account.margin_used_raw) : '—'}</span>
        </span>
        <div className={cn('mt-1 text-[10px] font-mono leading-none truncate whitespace-nowrap', marginTone.text)}>
          {account ? `${marginUsage.toFixed(1)}%${maxMargin !== null ? ` · max ${maxMargin.toFixed(1)}%` : ''}` : '\u00A0'}
        </div>
        <MicroBar ratio={marginRatio} barClass={marginTone.bar} />
      </Cell>

      <Cell
        label="Drawdown Max"
        title={`Peak-to-valley ${maxDd.toFixed(2)}% depuis le pic d'équité${bases.peakEquity !== null ? ` (${formatNumber(bases.peakEquity)} ${rawCur})` : ''} · seuil MAX_DRAWDOWN_PCT ${maxDdThreshold !== null ? `${maxDdThreshold.toFixed(1)}%` : 'non chargé'}${bases.maxTriggerEquity !== null ? ` · déclenche à ${formatNumber(bases.maxTriggerEquity)} ${rawCur}` : ''}`}
      >
        <span className={cn('inline-block -mx-1 px-1 font-mono text-[15px] font-semibold tabular-nums', maxDdTone.text)}>
          {account ? `${maxDd.toFixed(2)}%` : '—'}
        </span>
        <div className={cn('mt-1 text-[10px] font-mono leading-none truncate whitespace-nowrap', maxDdTone.text)}>
          Seuil {maxDdThreshold !== null ? `${maxDdThreshold.toFixed(1)}%` : '—'}
        </div>
        <MicroBar ratio={maxDdRatio} barClass={maxDdTone.bar} />
      </Cell>

      <Cell
        label="Daily DD"
        title={`Perte depuis l'équité de début de journée${bases.dayStartEquity !== null ? ` (${formatNumber(bases.dayStartEquity)} ${rawCur})` : ''} : ${dailyDd.toFixed(2)}%${
          dailyAboveStart ? ` — équité au-dessus du départ (${formatSigned(daily)} ${rawCur}), jauge à 0` : ''
        } · seuil MAX_DAILY_LOSS_PCT ${dailyThreshold !== null ? `${dailyThreshold.toFixed(1)}%` : 'non chargé'}${
          bases.dailyTriggerEquity !== null ? ` · déclenche à ${formatNumber(bases.dailyTriggerEquity)} ${rawCur}` : ''
        }`}
      >
        <span className={cn('inline-block -mx-1 px-1 font-mono text-[15px] font-semibold tabular-nums', dailyTone.text)}>
          {account ? `${dailyDd.toFixed(2)}%` : '—'}
        </span>
        <div className={cn('mt-1 text-[10px] font-mono leading-none truncate whitespace-nowrap', dailyAboveStart ? 'text-mut' : dailyTone.text)}>
          {dailyAboveStart ? `> départ · seuil ${dailyThreshold !== null ? `${dailyThreshold.toFixed(1)}%` : '—'}` : `Seuil ${dailyThreshold !== null ? `${dailyThreshold.toFixed(1)}%` : '—'}`}
        </div>
        <MicroBar ratio={dailyRatio} barClass={dailyTone.bar} />
      </Cell>
    </section>
  );
}
