import { useMemo, useState } from 'react';
import {
  ArrowDownRight,
  ArrowUpRight,
  Bot,
  Briefcase,
  Hand,
  Layers,
  LineChart,
  PieChart,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
  Wallet,
} from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import type { PositionItem } from '@/types/telemetry';
import { cn, formatDuration, formatPrice, formatSigned } from '@/lib/format';
import { tf, tr } from '@/lib/i18n';
import { CollapsibleSection, SectionControls } from '@/components/CollapsibleSection';

const POSITIONS_SECTION_IDS = ['positions-summary', 'positions-detail'];

type OriginFilter = 'all' | 'bot' | 'manual';
type SortKey = 'pnl_desc' | 'pnl_asc' | 'symbol' | 'volume_desc' | 'age_desc';

const SORT_LABELS: Record<SortKey, string> = {
  pnl_desc: 'PnL décroissant',
  pnl_asc: 'PnL croissant',
  symbol: 'Symbole (A→Z)',
  volume_desc: 'Volume décroissant',
  age_desc: 'Plus ancienne d’abord',
};

function fmtMoney(value: number, currency: string): string {
  return `${formatSigned(value)} ${currency}`;
}

function KpiCard({
  label,
  value,
  sub,
  tone = 'neutral',
  icon: Icon,
  hint,
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: 'neutral' | 'ok' | 'bad' | 'warn' | 'acc';
  icon: typeof Wallet;
  hint?: string;
}) {
  const toneCls =
    tone === 'ok'
      ? 'text-ok'
      : tone === 'bad'
        ? 'text-bad'
        : tone === 'warn'
          ? 'text-warn'
          : tone === 'acc'
            ? 'text-acc'
            : 'text-txt';
  const ringCls =
    tone === 'ok'
      ? 'border-ok/25 bg-ok/[0.05]'
      : tone === 'bad'
        ? 'border-bad/30 bg-bad/[0.06]'
        : tone === 'warn'
          ? 'border-warn/30 bg-warn/[0.05]'
          : tone === 'acc'
            ? 'border-acc/25 bg-acc/[0.05]'
            : 'border-line bg-panel/70';
  return (
    <div className={cn('rounded-lg border p-2.5 min-w-0', ringCls)} title={hint}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-[9.5px] uppercase tracking-wider text-dim truncate">{label}</span>
        <Icon className={cn('w-3.5 h-3.5 shrink-0', tone === 'neutral' ? 'text-dim' : toneCls)} />
      </div>
      <div className={cn('mt-1 font-mono text-base font-semibold tabular-nums leading-tight truncate', toneCls)} title={value}>
        {value}
      </div>
      {sub && <div className="mt-0.5 text-[10px] text-mut truncate" title={sub}>{sub}</div>}
    </div>
  );
}

function PositionRow({
  pos,
  isBot,
  isCent,
  pending,
  active,
  onChart,
}: {
  pos: PositionItem;
  isBot: boolean;
  isCent: boolean;
  pending: boolean;
  active: boolean;
  onChart: () => void;
}) {
  const pnlTone = pos.profit_raw > 0 ? 'text-ok' : pos.profit_raw < 0 ? 'text-bad' : 'text-txt';
  const priceMove = pos.current_price - pos.open_price;
  const moveTone = pos.side === 'BUY' ? (priceMove >= 0 ? 'text-ok' : 'text-bad') : priceMove <= 0 ? 'text-ok' : 'text-bad';
  return (
    <tr
      className={cn(
        'border-b border-line/50 last:border-b-0 transition-colors',
        active ? 'bg-acc/[0.07]' : 'hover:bg-white/[0.025]'
      )}
      title={active ? tr('Symbole affiché sur le Cockpit') : undefined}
    >
      <td className="px-2.5 py-2 whitespace-nowrap">
        <div className="flex items-center gap-2">
          <span className="font-mono text-xs font-semibold text-txt">{pos.symbol}</span>
          {pending && <span className="text-[9px] font-mono text-acc">SL/TP…</span>}
        </div>
        <div className="text-[9.5px] font-mono text-dim">#{pos.ticket}</div>
      </td>
      <td className="px-2.5 py-2 whitespace-nowrap">
        <span
          className={cn(
            'inline-flex items-center gap-1 text-[10px] font-bold font-mono px-1.5 py-0.5 rounded leading-none',
            pos.side === 'BUY' ? 'bg-ok/15 text-ok' : 'bg-bad/15 text-bad'
          )}
        >
          {pos.side === 'BUY' ? <ArrowUpRight className="w-3 h-3" /> : <ArrowDownRight className="w-3 h-3" />}
          {pos.side}
        </span>
      </td>
      <td className="px-2.5 py-2 font-mono text-[11px] text-txt tabular-nums whitespace-nowrap text-right">
        {pos.volume_lots.toFixed(2)}
      </td>
      <td className="px-2.5 py-2 font-mono text-[11px] text-mut tabular-nums whitespace-nowrap text-right">
        {formatPrice(pos.open_price, pos.symbol)}
      </td>
      <td className="px-2.5 py-2 font-mono text-[11px] tabular-nums whitespace-nowrap text-right">
        <div className="text-txt">{formatPrice(pos.current_price, pos.symbol)}</div>
        <div className={cn('text-[9.5px]', moveTone)}>
          {priceMove >= 0 ? '+' : ''}
          {formatPrice(priceMove, pos.symbol)}
        </div>
      </td>
      <td className={cn('px-2.5 py-2 font-mono tabular-nums whitespace-nowrap text-right', pnlTone)}>
        <div className="text-xs font-semibold">{formatSigned(pos.profit_raw)}</div>
        <div className="text-[9.5px] text-mut">
          {fmtMoney(pos.profit_standard, 'std')}
          {isCent ? ' (cent)' : ''}
        </div>
      </td>
      <td className="px-2.5 py-2 font-mono text-[10.5px] tabular-nums whitespace-nowrap text-right">
        <div className={pos.sl > 0 ? 'text-bad/90' : 'text-dim'}>{pos.sl > 0 ? formatPrice(pos.sl, pos.symbol) : '—'}</div>
        <div className={pos.tp > 0 ? 'text-ok/90' : 'text-dim'}>{pos.tp > 0 ? formatPrice(pos.tp, pos.symbol) : '—'}</div>
      </td>
      <td className="px-2.5 py-2 whitespace-nowrap">
        <span
          className={cn(
            'inline-flex items-center gap-1 text-[10px] font-medium px-1.5 py-0.5 rounded border leading-none',
            isBot ? 'border-acc/30 bg-acc/10 text-acc' : 'border-line bg-white/[0.04] text-mut'
          )}
          title={`Magic number ${pos.magic_number}`}
        >
          {isBot ? <Bot className="w-3 h-3" /> : <Hand className="w-3 h-3" />}
          {isBot ? 'Bot' : tr('Manuel')}
          <span className="font-mono text-[9px] text-dim">· {pos.magic_number}</span>
        </span>
      </td>
      <td className="px-2.5 py-2 font-mono text-[10.5px] text-mut whitespace-nowrap">{formatDuration(pos.open_time)}</td>
      <td className="px-2.5 py-2 whitespace-nowrap text-right">
        <button
          type="button"
          onClick={onChart}
          className="inline-flex items-center gap-1 rounded border border-line px-1.5 h-6 text-[10px] text-mut hover:text-txt hover:border-lineStrong transition-colors"
          title={tf('Afficher {symbol} sur le Cockpit', { symbol: pos.symbol })}
        >
          <LineChart className="w-3 h-3" />
          Graph
        </button>
      </td>
    </tr>
  );
}

export function PositionsView() {
  const positions = useTelemetryStore((s) => s.positions);
  const account = useTelemetryStore((s) => s.account);
  const config = useTelemetryStore((s) => s.config);
  const health = useTelemetryStore((s) => s.health);
  const selectedSymbol = useTelemetryStore((s) => s.selectedSymbol);
  const pendingLevels = useTelemetryStore((s) => s.pendingLevels);
  const setSelectedSymbol = useTelemetryStore((s) => s.setSelectedSymbol);
  const setActiveView = useTelemetryStore((s) => s.setActiveView);
  const [filter, setFilter] = useState<OriginFilter>('all');
  const [sort, setSort] = useState<SortKey>('pnl_desc');

  const cur = account?.currency ?? '';
  const isCent = Boolean(account && account.cent_scale > 1);
  const magic = config?.magic_number;

  const isBotPos = (p: PositionItem) => Boolean(magic != null && p.magic_number === magic);

  const stats = useMemo(() => {
    const totalRaw = positions.reduce((s, p) => s + p.profit_raw, 0);
    const totalStd = positions.reduce((s, p) => s + p.profit_standard, 0);
    const totalLots = positions.reduce((s, p) => s + p.volume_lots, 0);
    const botPos = positions.filter((p) => isBotPos(p));
    const manualPos = positions.filter((p) => !isBotPos(p));
    const botPnl = botPos.reduce((s, p) => s + p.profit_raw, 0);
    const manualPnl = manualPos.reduce((s, p) => s + p.profit_raw, 0);
    const winners = positions.filter((p) => p.profit_raw > 0);
    const losers = positions.filter((p) => p.profit_raw < 0);
    const sorted = [...positions].sort((a, b) => b.profit_raw - a.profit_raw);
    const best = sorted[0] ?? null;
    const worst = sorted.length > 0 ? sorted[sorted.length - 1] : null;
    const slCount = positions.filter((p) => p.sl > 0).length;
    const tpCount = positions.filter((p) => p.tp > 0).length;
    const unprotected = positions.filter((p) => p.sl <= 0).length;
    const buys = positions.filter((p) => p.side === 'BUY').length;
    const sells = positions.length - buys;
    return {
      totalRaw,
      totalStd,
      totalLots,
      botPos,
      manualPos,
      botPnl,
      manualPnl,
      winners,
      losers,
      best,
      worst,
      slCount,
      tpCount,
      unprotected,
      buys,
      sells,
    };
  }, [positions, magic]);

  const visible = useMemo(() => {
    const filtered = positions.filter((p) => {
      if (filter === 'bot') return isBotPos(p);
      if (filter === 'manual') return !isBotPos(p);
      return true;
    });
    const arr = [...filtered];
    switch (sort) {
      case 'pnl_asc':
        arr.sort((a, b) => a.profit_raw - b.profit_raw);
        break;
      case 'symbol':
        arr.sort((a, b) => a.symbol.localeCompare(b.symbol) || a.ticket - b.ticket);
        break;
      case 'volume_desc':
        arr.sort((a, b) => b.volume_lots - a.volume_lots || b.profit_raw - a.profit_raw);
        break;
      case 'age_desc':
        arr.sort((a, b) => (a.open_time ?? '').localeCompare(b.open_time ?? ''));
        break;
      case 'pnl_desc':
      default:
        arr.sort((a, b) => b.profit_raw - a.profit_raw);
        break;
    }
    return arr;
  }, [positions, filter, sort, magic]);

  const marginUsage = account?.margin_usage_pct ?? null;
  const totalTone: 'ok' | 'bad' | 'neutral' = stats.totalRaw > 0 ? 'ok' : stats.totalRaw < 0 ? 'bad' : 'neutral';
  const killActive = health?.bot_state === 'KILL_SWITCH_ACTIVE';

  const goChart = (symbol: string) => {
    setSelectedSymbol(symbol);
    setActiveView('cockpit');
  };

  return (
    <div className="h-full min-h-0 overflow-y-auto scrollbar-thin p-3 space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap px-0.5">
        <div className="flex items-center gap-1.5 flex-wrap text-[10.5px] text-mut min-w-0">
          <span className="font-semibold uppercase tracking-wider text-dim">Positions</span>
          <span className="text-dim hidden sm:inline">·</span>
          <span className="hidden sm:inline">{tr('Résumé, filtres et détail (lecture seule)')}</span>
        </div>
        <SectionControls ids={POSITIONS_SECTION_IDS} />
      </div>

      <CollapsibleSection
        id="positions-summary"
        headingLevel={1}
        icon={Briefcase}
        title={tr('Positions ouvertes')}
        defaultOpen
        badge={<span className="chip font-mono text-[10px] text-mut shrink-0">{positions.length}</span>}
        meta={
          killActive ? (
            <span className="hidden sm:inline chip font-mono text-[10px] text-bad border-bad/35 bg-bad/10 shrink-0">
              {tr('kill-switch actif · positions inchangées')}
            </span>
          ) : undefined
        }
        actions={
          <>
            <div className="inline-flex rounded-md border border-line overflow-hidden" role="group" aria-label={tr('Filtrer par origine')}>
              {(
                [
                  { id: 'all', label: tf('Toutes ({n})', { n: positions.length }) },
                  { id: 'bot', label: tf('Bot ({n})', { n: stats.botPos.length }) },
                  { id: 'manual', label: tf('Manuel ({n})', { n: stats.manualPos.length }) },
                ] as { id: OriginFilter; label: string }[]
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setFilter(opt.id)}
                  className={cn(
                    'px-2 h-7 text-[10.5px] font-medium transition-colors whitespace-nowrap',
                    filter === opt.id ? 'bg-acc/15 text-txt' : 'text-mut hover:text-txt hover:bg-white/[0.04]'
                  )}
                  aria-pressed={filter === opt.id}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <label className="hidden md:flex items-center gap-1 text-[10px] text-dim">
              <span className="sr-only">{tr('Trier les positions')}</span>
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value as SortKey)}
                className="h-7 rounded-md border border-line bg-panel px-1.5 text-[10.5px] text-txt outline-none focus:border-acc/60"
                aria-label={tr('Trier les positions')}
              >
                {(Object.keys(SORT_LABELS) as SortKey[]).map((k) => (
                  <option key={k} value={k}>
                    {tr(SORT_LABELS[k])}
                  </option>
                ))}
              </select>
            </label>
          </>
        }
        bodyClassName="p-3 grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2"
      >
          <KpiCard
            label={tr('Positions ouvertes')}
            value={String(positions.length)}
            sub={tf('{buys} achat · {sells} vente · {manual} manuel', { buys: stats.buys, sells: stats.sells, manual: stats.manualPos.length })}
            icon={Briefcase}
            tone="acc"
          />
          <KpiCard
            label={tr('PnL flottant total')}
            value={account ? fmtMoney(stats.totalRaw, cur) : formatSigned(stats.totalRaw)}
            sub={`${isCent ? `${fmtMoney(stats.totalStd, 'std')} · ` : ''}${tf('{w} gagnante(s) / {l} perdante(s)', { w: stats.winners.length, l: stats.losers.length })}`}
            icon={stats.totalRaw >= 0 ? TrendingUp : TrendingDown}
            tone={totalTone}
            hint={tr('Somme du PnL flottant de toutes les positions ouvertes')}
          />
          <KpiCard
            label={tr('PnL Bot / Manuel')}
            value={`${formatSigned(stats.botPnl)} / ${formatSigned(stats.manualPnl)}`}
            sub={tf('Bot {b} pos.{magic} · Manuel {m} pos.', { b: stats.botPos.length, magic: magic != null ? ` · magic ${magic}` : '', m: stats.manualPos.length })}
            icon={Bot}
            tone={stats.botPnl > 0 ? 'ok' : stats.botPnl < 0 ? 'bad' : 'neutral'}
            hint={tr('Répartition du PnL flottant entre les positions ouvertes par le bot (magic number) et les positions manuelles')}
          />
          <KpiCard
            label={tr('Exposition (lots)')}
            value={stats.totalLots.toFixed(2)}
            sub={tf('{bot} bot · {manual} manuel', { bot: stats.botPos.reduce((s, p) => s + p.volume_lots, 0).toFixed(2), manual: stats.manualPos.reduce((s, p) => s + p.volume_lots, 0).toFixed(2) })}
            icon={Layers}
            hint={tr('Volume cumulé des positions ouvertes en lots')}
          />
          <KpiCard
            label={tr('Marge utilisée')}
            value={account ? `${account.margin_used_raw.toFixed(2)} ${cur}` : '—'}
            sub={
              account
                ? tf('{usage} · libre {free} {cur}', { usage: marginUsage != null ? `${marginUsage.toFixed(2)}%` : '—', free: account.margin_free_raw.toFixed(2), cur })
                : tr('Compte indisponible')
            }
            icon={Wallet}
            tone={marginUsage != null && config?.max_margin_usage_pct != null && marginUsage >= config.max_margin_usage_pct ? 'bad' : 'neutral'}
            hint={tr('Marge immobilisée par les positions ouvertes et marge libre restante')}
          />
          <KpiCard
            label={tr('Meilleur / pire trade')}
            value={stats.best ? `${formatSigned(stats.best.profit_raw)}` : '—'}
            sub={
              stats.best && stats.worst
                ? tf('Meilleur {b} · Pire {w} {pnl}', { b: stats.best.symbol, w: stats.worst.symbol, pnl: formatSigned(stats.worst.profit_raw) })
                : tr('Aucune position ouverte')
            }
            icon={PieChart}
            tone={stats.best ? (stats.best.profit_raw >= 0 ? 'ok' : 'bad') : 'neutral'}
            hint={tr('Position avec le PnL flottant le plus élevé et la plus faible')}
          />
          <KpiCard
            label={tr('SL / TP protégées')}
            value={`${stats.slCount} SL · ${stats.tpCount} TP`}
            sub={
              stats.unprotected > 0
                ? tf('{n} position(s) sans SL', { n: stats.unprotected })
                : tr('Toutes les positions ont un SL')
            }
            icon={ShieldCheck}
            tone={stats.unprotected > 0 ? 'warn' : 'ok'}
            hint={tr("Positions disposant d'un stop loss (SL) et d'un take profit (TP)")}
          />
        </CollapsibleSection>

      <CollapsibleSection
        id="positions-detail"
        headingLevel={2}
        icon={Briefcase}
        title={tr('Détail des positions')}
        defaultOpen
        badge={<span className="text-[10px] font-mono text-mut">{tf('{n} affichée(s)', { n: visible.length })}</span>}
        meta={
          <span className="text-[10px] text-dim hidden sm:inline">
            {tr("Lecture seule — aucune position n'est modifiée depuis cet onglet")}
          </span>
        }
      >
        {positions.length === 0 ? (
          <div className="py-10 text-center text-xs text-dim">
            <Briefcase className="w-6 h-6 mx-auto text-dim/60 mb-2" />
            {tr('Aucune position ouverte pour le moment.')}
            {killActive && <div className="mt-1 text-bad/80">{tr('Kill-switch actif — nouvelles entrées bloquées.')}</div>}
          </div>
        ) : visible.length === 0 ? (
          <div className="py-8 text-center text-xs text-dim">
            {tr('Aucune position pour ce filtre.')}
            <div className="mt-2">
              <button type="button" onClick={() => setFilter('all')} className="btn-ghost">
                {tr('Afficher toutes les positions')}
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="hidden md:block overflow-auto max-h-[65vh] scrollbar-thin">
              <table className="w-full min-w-[860px] border-collapse text-left">
                <thead className="sticky top-0 z-10">
                  <tr className="border-b border-line bg-card text-[9.5px] uppercase tracking-wider text-dim">
                    <th className="px-2.5 py-1.5 font-semibold">{tr('Symbole / Ticket')}</th>
                    <th className="px-2.5 py-1.5 font-semibold">{tr('Sens')}</th>
                    <th className="px-2.5 py-1.5 font-semibold text-right">{tr('Volume')}</th>
                    <th className="px-2.5 py-1.5 font-semibold text-right">{tr('Entrée')}</th>
                    <th className="px-2.5 py-1.5 font-semibold text-right">{tr('Prix actuel')}</th>
                    <th className="px-2.5 py-1.5 font-semibold text-right">{tr('PnL flottant')}</th>
                    <th className="px-2.5 py-1.5 font-semibold text-right">{tr('SL / TP')}</th>
                    <th className="px-2.5 py-1.5 font-semibold">{tr('Origine')}</th>
                    <th className="px-2.5 py-1.5 font-semibold">{tr('Durée')}</th>
                    <th className="px-2.5 py-1.5 font-semibold text-right">{tr('Cockpit')}</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((pos) => (
                    <PositionRow
                      key={pos.ticket}
                      pos={pos}
                      isBot={isBotPos(pos)}
                      isCent={isCent}
                      pending={Boolean(pendingLevels[pos.ticket])}
                      active={pos.symbol === selectedSymbol}
                      onChart={() => goChart(pos.symbol)}
                    />
                  ))}
                </tbody>
              </table>
            </div>

            <div className="md:hidden p-2 space-y-2">
              {visible.map((pos) => {
                const isBot = isBotPos(pos);
                const pnlTone = pos.profit_raw > 0 ? 'text-ok' : pos.profit_raw < 0 ? 'text-bad' : 'text-txt';
                return (
                  <article
                    key={pos.ticket}
                    className={cn(
                      'rounded-lg border p-2.5 bg-panel/60',
                      pos.symbol === selectedSymbol ? 'border-acc/45' : 'border-line'
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-1.5 min-w-0 flex-wrap">
                        <span
                          className={cn(
                            'text-[9.5px] font-bold font-mono px-1.5 py-0.5 rounded leading-none',
                            pos.side === 'BUY' ? 'bg-ok/15 text-ok' : 'bg-bad/15 text-bad'
                          )}
                        >
                          {pos.side}
                        </span>
                        <span className="text-xs font-semibold font-mono text-txt">{pos.symbol}</span>
                        <span className="text-[10px] font-mono text-mut">{pos.volume_lots.toFixed(2)} lot</span>
                        <span
                          className={cn(
                            'inline-flex items-center gap-1 text-[9.5px] px-1.5 py-0.5 rounded border leading-none',
                            isBot ? 'border-acc/30 bg-acc/10 text-acc' : 'border-line bg-white/[0.04] text-mut'
                          )}
                        >
                          {isBot ? <Bot className="w-3 h-3" /> : <Hand className="w-3 h-3" />}
                          {isBot ? 'Bot' : tr('Manuel')} · {pos.magic_number}
                        </span>
                      </div>
                      <div className={cn('text-right font-mono shrink-0', pnlTone)}>
                        <div className="text-sm font-semibold tabular-nums">{formatSigned(pos.profit_raw)}</div>
                        <div className="text-[9.5px] text-mut">{formatSigned(pos.profit_standard)} std</div>
                      </div>
                    </div>
                    <div className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[10px] font-mono">
                      <div className="flex justify-between gap-2">
                        <span className="text-dim">Ticket</span>
                        <span className="text-mut">#{pos.ticket}</span>
                      </div>
                      <div className="flex justify-between gap-2">
                        <span className="text-dim">{tr('Durée')}</span>
                        <span className="text-mut">{formatDuration(pos.open_time)}</span>
                      </div>
                      <div className="flex justify-between gap-2">
                        <span className="text-dim">{tr('Entrée')}</span>
                        <span className="text-txt">{formatPrice(pos.open_price, pos.symbol)}</span>
                      </div>
                      <div className="flex justify-between gap-2">
                        <span className="text-dim">{tr('Actuel')}</span>
                        <span className="text-txt">{formatPrice(pos.current_price, pos.symbol)}</span>
                      </div>
                      <div className="flex justify-between gap-2">
                        <span className="text-dim">SL</span>
                        <span className={pos.sl > 0 ? 'text-bad/90' : 'text-dim'}>{pos.sl > 0 ? formatPrice(pos.sl, pos.symbol) : '—'}</span>
                      </div>
                      <div className="flex justify-between gap-2">
                        <span className="text-dim">TP</span>
                        <span className={pos.tp > 0 ? 'text-ok/90' : 'text-dim'}>{pos.tp > 0 ? formatPrice(pos.tp, pos.symbol) : '—'}</span>
                      </div>
                    </div>
                    <div className="mt-2 flex justify-end">
                      <button
                        type="button"
                        onClick={() => goChart(pos.symbol)}
                        className="inline-flex items-center gap-1 rounded border border-line px-2 h-7 text-[10.5px] text-mut hover:text-txt hover:border-lineStrong transition-colors"
                      >
                        <LineChart className="w-3 h-3" /> {tr('Voir sur le graphique')}
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          </>
        )}
      </CollapsibleSection>

      <div className="flex items-center gap-2 text-[10px] text-dim px-1">
        <Bot className="w-3.5 h-3.5 shrink-0" />
        {tf("Les positions « Bot » portent le magic number configuré ({magic}) ; les autres sont considérées comme manuelles. PnL affiché en devise du compte{suffix}. Aucune action de clôture n'est disponible depuis cet onglet.", { magic: String(magic ?? '—'), suffix: isCent ? tr(' (cent) et en unités standard') : '' })}
      </div>
    </div>
  );
}
