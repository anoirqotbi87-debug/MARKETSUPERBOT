import { useMemo, useState } from 'react';
import {
  Activity,
  ArrowRight,
  Brain,
  Briefcase,
  CheckCircle2,
  Filter,
  Lightbulb,
  LineChart,
  ListFilter,
  Radio,
  Search,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
  XCircle,
  type LucideIcon,
} from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import type { BotConfigPayload, LogEntry, ScanStatus } from '@/types/telemetry';
import { LEVEL_STYLES, cn, formatLag, formatSigned, formatUtcDateTime, formatUtcTime } from '@/lib/format';
import { tf, tr, useLang } from '@/lib/i18n';
import { CollapsibleSection, SectionControls } from '@/components/CollapsibleSection';

const EXEC_SECTION_IDS = ['exec-scanner', 'exec-pipeline', 'exec-monitoring', 'exec-plain', 'exec-events'];

type NodeStatus = 'ok' | 'warn' | 'bad' | 'idle';

interface PipelineNode {
  id: string;
  title: string;
  subtitle: string;
  status: NodeStatus;
  metric: string;
  reason: string;
  plain: string;
  simple: string;
  icon: LucideIcon;
}

const REJECTION_GLOSSARY: Array<{ code: string; plain: string }> = [
  { code: 'spread_too_high', plain: "Le coût d'entrée est trop élevé (écart achat/vente anormal) : le bot préfère attendre un meilleur moment." },
  { code: 'spread_cost_too_high', plain: "Le spread représente une part trop importante de la variation habituelle du prix (ATR) : l'entrée coûterait plus qu'elle ne peut rapporter, le bot attend un moment moins cher." },
  { code: 'kill_switch_active', plain: "Le disjoncteur de sécurité bloque les nouvelles entrées après une perte ou un drawdown excessif. Les positions ouvertes restent gérées normalement." },
  { code: 'bot_paused', plain: "Les nouvelles entrées sont suspendues (pause manuelle ou après réinitialisation). Un clic sur Start les réautorise." },
  { code: 'ml_confidence_low', plain: "Le signal est trop incertain : le modèle n'atteint pas le niveau de confiance minimum configuré." },
  { code: 'engine_off', plain: "Le moteur de signaux (IA / règles) est désactivé : aucune prévision d'achat ou de vente n'est produite." },
  { code: 'insufficient_bars', plain: "Pas encore assez de bougies dans l'historique pour calculer un signal fiable sur ce symbole." },
  { code: 'rr_below_min', plain: "Le gain potentiel est trop faible par rapport au risque pris (ratio rendement/risque insuffisant)." },
  { code: 'stale_tick_lag', plain: "Les prix reçus sont trop anciens ou le marché est fermé : le bot attend des données fraîches avant d'agir." },
  { code: 'max_positions_reached', plain: "Le nombre maximum de positions ouvertes en même temps est atteint : le bot ne peut plus en ouvrir." },
  { code: 'max_lots_reached', plain: "Le volume total maximal (lots) est atteint : le bot protège le compte contre une exposition excessive." },
  { code: 'margin_limit', plain: "La marge utilisée approche le plafond : le bot évite de surcharger le compte et de risquer un appel de marge." },
  { code: 'loss_cooldown', plain: "Le bot s'accorde une courte pause après une perte sur ce symbole (cooldown) pour éviter d'enchaîner les mauvais trades." },
  { code: 'stops_invalid', plain: "Impossible de placer un stop loss ou take profit valide (distance minimale du courtier) : l'ordre est refusé." },
  { code: 'algo_trading_disabled', plain: "Le terminal MT5 n'autorise pas le trading automatique (bouton Algo Trading désactivé) : aucun ordre ne peut partir." },
  { code: 'mt5_disconnected', plain: "La connexion au courtier MT5 est coupée : le bot ne voit plus les prix et ne peut pas envoyer d'ordre." },
  { code: 'no_direction', plain: "Le marché n'a pas de direction claire (les règles achat/vente et le RSI ne s'accordent pas) : le bot préfère rester à l'écart." },
  { code: 'conf_below_min', plain: "La force du signal est sous le seuil minimal configuré : le bot attend une configuration plus nette." },
  { code: 'adx_below_min', plain: "Le marché est sans tendance nette (ADX sous le seuil) : le bot évite les zones de va-et-vient où le stop part avant le mouvement." },
  { code: 'h1_trend_conflict', plain: "Le signal horaire (H1) contredit l'unité de temps courte : le bot ne prend que les trades alignés avec la tendance supérieure." },
  { code: 'outside_session', plain: "Hors de la plage horaire de trading configurée : le bot ne travaille que pendant les heures de liquidité choisies." },
  { code: 'bot_not_running', plain: "Le bot n'est pas en marche : aucune nouvelle entrée n'est déclenchée." },
  { code: 'reconciliation_pending', plain: "Le bot vérifie qu'une opération précédente n'a pas été perdue chez le courtier avant d'ouvrir une nouvelle position sur ce symbole." },
  { code: 'one_entry_per_bar', plain: "Une position a déjà été ouverte sur ce symbole pendant cette bougie : le bot n'en ouvre pas une deuxième (une entrée par bougie)." },
  { code: 'max_daily_loss', plain: "La perte journalière maximale autorisée est atteinte : le bot arrête les nouvelles entrées." },
  { code: 'max_drawdown', plain: "Le drawdown maximal autorisé est atteint : le bot protège le compte et bloque les nouvelles entrées." },
  { code: 'max_total_lots', plain: "Le volume total maximal (lots) est atteint : le bot protège le compte contre une exposition excessive." },
  { code: 'max_trades_per_day', plain: "Le nombre maximal de trades par jour est atteint : le bot attend le lendemain pour trader à nouveau." },
  { code: 'risk_budget', plain: "Le risque calculé pour ce trade dépasse le budget autorisé (taille minimale trop grande pour le capital) : le bot refuse l'entrée." },
  { code: 'live_trading_not_allowed', plain: "Le trading réel n'est pas autorisé dans la configuration (.env) : aucun ordre réel n'est envoyé." },
  { code: 'account_unavailable', plain: "Les données du compte courtier ne sont pas disponibles : le bot ne peut pas évaluer le risque." },
  { code: 'risk_state_invalid', plain: "L'état de risque sauvegardé est illisible : le bot bloque les entrées par sécurité." },
  { code: 'spec_missing', plain: "Les spécifications du symbole ne sont pas disponibles auprès du courtier." },
  { code: 'execution_error', plain: "Une erreur technique est survenue pendant la tentative d'ordre : le bot réessaiera au prochain cycle." },
  { code: 'broker_outcome_unknown', plain: "Le courtier n'a pas confirmé l'issue de l'ordre : le bot suspend ce symbole le temps de vérifier les positions réelles." },
  { code: 'reconciliation_required', plain: "L'issue de l'ordre est incertaine : le bot suspend ce symbole et vérifie les positions chez le courtier avant de réessayer." },
  { code: 'no_result', plain: "Aucun résultat d'exécution n'a été retourné : le bot réessaiera au prochain cycle." },
  { code: 'order_filled', plain: "Ordre accepté et exécuté par le courtier : une position réelle a été ouverte (ticket indiqué)." },
  { code: 'unknown', plain: "Motif non répertorié par l'interface : consultez le code et le détail technique." },
];

const REASON_PLAIN: Record<string, string> = Object.fromEntries(REJECTION_GLOSSARY.map((i) => [i.code, i.plain]));

const REASON_TITLES: Record<string, string> = {
  ml_confidence_low: 'Signaux pas assez sûrs',
  no_direction: 'Aucune direction claire',
  conf_below_min: 'Confiance sous le seuil minimal',
  adx_below_min: 'Marché sans tendance (ADX)',
  h1_trend_conflict: 'Tendance H1 opposée',
  outside_session: 'Hors plage horaire',
  spread_too_high: 'Spread trop large',
  spread_cost_too_high: 'Spread trop cher / ATR',
  rr_below_min: 'Gain potentiel insuffisant (RR)',
  stops_invalid: 'Stop loss / take profit invalides',
  insufficient_bars: 'Pas assez de bougies',
  engine_off: 'Moteur de signaux éteint',
  loss_cooldown: 'Pause après une perte (cooldown)',
  reconciliation_pending: 'Vérification courtier en cours',
  one_entry_per_bar: 'Une seule entrée par bougie',
  bot_paused: 'Bot en pause',
  bot_not_running: 'Bot arrêté',
  kill_switch_active: 'Kill-switch actif',
  max_positions_reached: 'Limite de positions atteinte',
  max_total_lots: 'Limite de lots atteinte',
  max_lots_reached: 'Limite de lots atteinte',
  margin_limit: 'Marge insuffisante',
  risk_budget: 'Budget de risque insuffisant',
  max_drawdown: 'Drawdown maximal atteint',
  max_daily_loss: 'Perte journalière maximale atteinte',
  max_trades_per_day: 'Limite de trades par jour atteinte',
  live_trading_not_allowed: 'Trading réel non autorisé',
  account_unavailable: 'Compte courtier indisponible',
  risk_state_invalid: 'État de risque invalide',
  spec_missing: 'Spécifications symbole manquantes',
  broker_outcome_unknown: 'Issue courtier inconnue',
  reconciliation_required: 'Réconciliation requise',
  execution_error: 'Erreur technique d’exécution',
  order_filled: 'Ordre exécuté',
};

const SCAN_STATUS_UI: Record<ScanStatus, { label: string; badge: string; icon: LucideIcon }> = {
  executed: { label: 'Exécuté', badge: 'border-ok/35 bg-ok/15 text-ok', icon: CheckCircle2 },
  rejected: { label: 'Rejeté', badge: 'border-warn/30 bg-warn/10 text-warn', icon: XCircle },
  blocked: { label: 'Bloqué', badge: 'border-orange-400/30 bg-orange-400/10 text-orange-400', icon: ShieldAlert },
  failed: { label: 'Échoué', badge: 'border-bad/35 bg-bad/15 text-bad', icon: ShieldAlert },
};

function reasonTitle(code: string): string {
  return tr(REASON_TITLES[code] ?? code);
}

function reasonPlain(code: string): string {
  return tr(REASON_PLAIN[code] ?? REASON_PLAIN.unknown);
}

function agoLabel(tsSec: number): string {
  const diff = Math.max(0, Date.now() / 1000 - tsSec);
  if (diff < 60) return tf('il y a {n} s', { n: Math.round(diff) });
  if (diff < 3600) return tf('il y a {n} min', { n: Math.round(diff / 60) });
  if (diff < 86400) return tf('il y a {n} h', { n: (diff / 3600).toFixed(1) });
  return tf('il y a {n} j', { n: Math.round(diff / 86400) });
}

const STATUS_UI: Record<NodeStatus, { dot: string; border: string; text: string; label: string }> = {
  ok: { dot: 'bg-ok', border: 'border-ok/25', text: 'text-ok', label: 'OK' },
  warn: { dot: 'bg-warn', border: 'border-warn/30', text: 'text-warn', label: 'ATTENTION' },
  bad: { dot: 'bg-bad', border: 'border-bad/35', text: 'text-bad', label: 'BLOQUÉ' },
  idle: { dot: 'bg-dim', border: 'border-line', text: 'text-mut', label: 'INACTIF' },
};

function spreadLimitFor(symbol: string, config: BotConfigPayload | null): number | null {
  if (!config) return null;
  const s = symbol.toUpperCase();
  if ((s.includes('XAU') || s.includes('XAG')) && config.max_spread_points_metals != null) return config.max_spread_points_metals;
  if ((s.includes('BTC') || s.includes('ETH')) && config.max_spread_points_crypto != null) return config.max_spread_points_crypto;
  return config.max_spread_points;
}

function MonitorTile({
  label,
  value,
  sub,
  tone = 'neutral',
  title,
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: 'neutral' | 'ok' | 'warn' | 'bad' | 'acc';
  title?: string;
}) {
  const toneCls =
    tone === 'ok' ? 'text-ok' : tone === 'warn' ? 'text-warn' : tone === 'bad' ? 'text-bad' : tone === 'acc' ? 'text-acc' : 'text-txt';
  return (
    <div className="rounded-lg border border-line bg-panel/60 px-2.5 py-2 min-w-0" title={title}>
      <div className="text-[9.5px] uppercase tracking-wider text-dim leading-tight truncate">{label}</div>
      <div className={cn('mt-1 font-mono text-sm font-semibold tabular-nums truncate', toneCls)}>{value}</div>
      {sub && <div className="mt-0.5 text-[10px] text-mut truncate">{sub}</div>}
    </div>
  );
}

function ddTone(value: number | null, limit: number | null): 'neutral' | 'ok' | 'warn' | 'bad' {
  if (value === null || limit === null || limit <= 0) return 'neutral';
  const ratio = value / limit;
  if (ratio >= 1) return 'bad';
  if (ratio >= 0.7) return 'warn';
  return 'ok';
}

export function ExecutionView() {
  const lang = useLang();
  const health = useTelemetryStore((s) => s.health);
  const config = useTelemetryStore((s) => s.config);
  const account = useTelemetryStore((s) => s.account);
  const positions = useTelemetryStore((s) => s.positions);
  const ticks = useTelemetryStore((s) => s.ticks);
  const logs = useTelemetryStore((s) => s.logs);
  const pendingLevels = useTelemetryStore((s) => s.pendingLevels);
  const scanRecords = useTelemetryStore((s) => s.scanRecords);
  const scanStats = useTelemetryStore((s) => s.scanStats);
  const setSelectedSymbol = useTelemetryStore((s) => s.setSelectedSymbol);
  const setActiveView = useTelemetryStore((s) => s.setActiveView);

  const [scanStatus, setScanStatus] = useState<'ALL' | ScanStatus>('ALL');
  const [scanSymbol, setScanSymbol] = useState('ALL');
  const [eventType, setEventType] = useState<'ALL' | 'TRADE' | 'RISK' | 'ERROR'>('ALL');
  const [eventSymbol, setEventSymbol] = useState('');
  const [eventSearch, setEventSearch] = useState('');

  const threshold = config?.ml_confidence_threshold ?? null;

  const spreadRows = useMemo(() => {
    const rows: Array<{ symbol: string; spread: number | null; limit: number | null; exceeded: boolean; lagMs: number | null }> = [];
    const known = new Set<string>();
    (config?.symbols ?? []).forEach((s) => known.add(s));
    ticks.forEach((_, s) => known.add(s));
    ticks.forEach((t, symbol) => {
      const limit = spreadLimitFor(symbol, config);
      rows.push({
        symbol,
        spread: t.spread_points,
        limit,
        exceeded: limit !== null && t.spread_points > limit,
        lagMs: null,
      });
    });
    known.forEach((s) => {
      if (!rows.some((r) => r.symbol === s)) {
        rows.push({ symbol: s, spread: null, limit: spreadLimitFor(s, config), exceeded: false, lagMs: null });
      }
    });
    return rows.sort((a, b) => a.symbol.localeCompare(b.symbol));
  }, [ticks, config]);

  const scanWindow = useMemo(() => scanRecords.slice(0, 60), [scanRecords]);

  const scanSymbols = useMemo(() => {
    const set = new Set<string>();
    scanRecords.forEach((r) => set.add(r.symbol));
    Object.keys(scanStats?.by_symbol ?? {}).forEach((s) => set.add(s));
    (config?.symbols ?? []).forEach((s) => set.add(s));
    set.delete('');
    return Array.from(set).sort();
  }, [scanRecords, scanStats, config?.symbols]);

  const filteredScans = useMemo(
    () =>
      scanRecords.filter(
        (r) => (scanStatus === 'ALL' || r.status === scanStatus) && (scanSymbol === 'ALL' || r.symbol === scanSymbol)
      ),
    [scanRecords, scanStatus, scanSymbol]
  );

  const scanTotals = useMemo(() => {
    if (scanStats) {
      return {
        scanned: scanStats.scanned,
        signals: scanStats.signals,
        executed: scanStats.executed,
        rejected: scanStats.rejected,
        blocked: scanStats.blocked,
        failed: scanStats.failed,
      };
    }
    const acc = { scanned: 0, signals: 0, executed: 0, rejected: 0, blocked: 0, failed: 0 };
    scanRecords.forEach((r) => {
      acc.scanned += 1;
      acc[r.status] += 1;
      if (r.side) acc.signals += 1;
    });
    return acc;
  }, [scanStats, scanRecords]);

  const topScanReasons = useMemo(() => {
    const nonExecuted = scanWindow.filter((r) => r.status !== 'executed');
    const byReason = new Map<string, number>();
    nonExecuted.forEach((r) => byReason.set(r.reason_code, (byReason.get(r.reason_code) ?? 0) + 1));
    const total = nonExecuted.length || 1;
    return Array.from(byReason.entries())
      .map(([code, count]) => ({ code, count, pct: Math.round((count / total) * 100) }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 6);
  }, [scanWindow]);

  const eventRows = useMemo(() => {
    const levels: LogEntry['level'][] = ['TRADE', 'RISK', 'ERROR'];
    const sym = eventSymbol.trim().toUpperCase();
    const q = eventSearch.trim().toLowerCase();
    return logs
      .filter((l) => levels.includes(l.level))
      .filter((l) => {
        if (eventType === 'ALL') return true;
        if (eventType === 'ERROR') return l.level === 'ERROR';
        return l.level === eventType;
      })
      .filter((l) => !sym || l.message.toUpperCase().includes(sym) || l.source.toUpperCase().includes(sym) || JSON.stringify(l.metadata ?? {}).toUpperCase().includes(sym))
      .filter((l) => !q || l.message.toLowerCase().includes(q) || l.source.toLowerCase().includes(q))
      .slice(0, 150);
  }, [logs, eventType, eventSymbol, eventSearch]);

  const killActive = health?.bot_state === 'KILL_SWITCH_ACTIVE';
  const live = health?.execution_mode === 'LIVE_MT5';

  const nodes = useMemo<PipelineNode[]>(() => {
    void lang;
    const lastRiskLog = logs.find(
      (l) =>
        (l.level === 'RISK' || l.level === 'WARN' || l.level === 'ERROR') &&
        /kill[- ]switch|max_daily_loss|max_drawdown/i.test(l.message) &&
        !/health: kill_switch active/i.test(l.message)
    );
    const lastSpreadLog = logs.find((l) => /spread/i.test(l.message) && (l.level === 'WARN' || l.level === 'ERROR' || l.level === 'RISK'));
    const lastSignalLog = logs.find((l) => l.source === 'ML' || /signal|confiance|confidence/i.test(l.message));
    const lastTradeLog = logs.find((l) => l.level === 'TRADE');
    const riskGuardActive = Boolean(health?.active_agents?.some((a) => /riskguard/i.test(a)));

    const cyclePaused = health?.bot_state === 'KILL_SWITCH_ACTIVE' || health?.bot_state === 'PAUSED';
    const tickStatus: NodeStatus = !health
      ? 'idle'
      : !health.mt5_connected
        ? 'bad'
        : cyclePaused
          ? 'idle'
          : health.tick_lag_ms > 5000
            ? 'warn'
            : 'ok';
    const tickReason = !health
      ? tr('Télémétrie non initialisée')
      : !health.mt5_connected
        ? tr('MT5 déconnecté — aucun tick reçu')
        : cyclePaused
          ? tf("Cycle en pause ({state}) : les ticks ne sont plus rafraîchis, le lag affiché n'est pas une anomalie", { state: health.bot_state })
          : health.tick_lag_ms > 5000
            ? tf('Dernier tick vieux de {lag} (marché possiblement fermé ou flux figé)', { lag: formatLag(health.tick_lag_ms) })
            : tr('Flux de ticks actif');

    const exceeded = spreadRows.filter((r) => r.exceeded);
    const lagExceeded = Boolean(health && health.tick_lag_ms > 5000 && !cyclePaused);
    const filterStatus: NodeStatus = !health ? 'idle' : exceeded.length > 0 ? 'warn' : lagExceeded ? 'warn' : 'ok';
    const filterReason =
      exceeded.length > 0
        ? tf('Spread au-dessus de la limite : {list}', { list: exceeded.map((r) => `${r.symbol} ${r.spread}/${r.limit} pts`).join(', ') })
        : lastSpreadLog
          ? tf('{time} UTC · {msg}', { time: formatUtcTime(lastSpreadLog.timestamp), msg: lastSpreadLog.message })
          : lagExceeded
            ? tf('Lag {lag} > 5 s (seuil de filtre lag non exposé par le backend)', { lag: formatLag(health?.tick_lag_ms) })
            : tr('Spreads sous les limites configurées');

    const scannedTotal = scanStats?.scanned ?? 0;
    const executedTotal = scanStats?.executed ?? 0;
    const latestDirectional = scanRecords.find((r) => r.side) ?? null;
    const engineMode = config?.signal_engine_mode ?? '—';
    const engineOff = !config || engineMode === 'OFF';
    const signalStatus: NodeStatus = engineOff ? 'warn' : executedTotal > 0 ? 'ok' : 'idle';
    const directionalPct = latestDirectional
      ? latestDirectional.direction_proba !== null
        ? tf('{p}% (seuil {t}%)', { p: (latestDirectional.direction_proba * 100).toFixed(1), t: (latestDirectional.threshold * 100).toFixed(0) })
        : tf('confiance {p}%', { p: (latestDirectional.confidence * 100).toFixed(1) })
      : '';
    const signalReason = engineOff
      ? tf('Moteur de signaux {mode} — aucun signal exploitable', { mode: engineMode })
      : latestDirectional
        ? tf('Dernier {side} {symbol} {pct} · {status} ({reason})', {
            side: latestDirectional.side,
            symbol: latestDirectional.symbol,
            pct: directionalPct,
            status: tr(SCAN_STATUS_UI[latestDirectional.status].label),
            reason: latestDirectional.reason_code,
          })
        : scannedTotal > 0
          ? tf('{n} évaluation(s) scannée(s), aucune direction retenue pour l’instant', { n: scannedTotal })
          : lastSignalLog
            ? tf('{time} UTC · {msg}', { time: formatUtcTime(lastSignalLog.timestamp), msg: lastSignalLog.message })
            : tr('Aucun scan enregistré pour l’instant');

    const riskStatus: NodeStatus = killActive ? 'bad' : health?.bot_state === 'PAUSED' ? 'warn' : riskGuardActive ? 'ok' : 'idle';
    const riskReason = killActive
      ? lastRiskLog
        ? tf('{time} UTC · {msg}', { time: formatUtcTime(lastRiskLog.timestamp), msg: lastRiskLog.message })
        : tr('Kill-switch actif')
      : health?.bot_state === 'PAUSED'
        ? tr('Bot en pause — RiskGuard veille')
        : riskGuardActive
          ? tf('Agents actifs : {list}', { list: health?.active_agents.join(', ') })
          : tr('RiskGuard non détecté dans les agents actifs');

    const orderStatus: NodeStatus = !health
      ? 'idle'
      : !health.mt5_connected
        ? 'bad'
        : killActive
          ? 'bad'
          : !live
            ? 'warn'
            : health.bot_state === 'PAUSED'
              ? 'warn'
              : !health.algo_trading_enabled
                ? 'warn'
                : 'ok';
    const orderReason = !health
      ? tr('Télémétrie non initialisée')
      : !health.mt5_connected
        ? tr('MT5 déconnecté — ordres impossibles')
        : killActive
          ? tr('Nouvelles entrées bloquées par le kill-switch (positions existantes conservées)')
          : !live
            ? tf("Mode {mode} — pas d'ordre réel", { mode: health.execution_mode })
            : health.bot_state === 'PAUSED'
              ? tr('Bot en pause — entrées suspendues')
              : !health.algo_trading_enabled
                ? tr('Algo trading désactivé côté terminal MT5/licence')
                : lastTradeLog
                  ? tf('{time} UTC · {msg}', { time: formatUtcTime(lastTradeLog.timestamp), msg: lastTradeLog.message })
                  : tr('Aucun événement TRADE dans le flux de logs courant');

    const unprotected = positions.filter((p) => !(p.sl > 0) || !(p.tp > 0));
    const pendingCount = Object.keys(pendingLevels).length;
    const levelsStatus: NodeStatus = positions.length === 0 ? 'idle' : pendingCount > 0 ? 'warn' : unprotected.length > 0 ? 'warn' : 'ok';
    const levelsReason =
      positions.length === 0
        ? tr('Aucune position ouverte à protéger')
        : pendingCount > 0
          ? tf('{n} modification(s) SL/TP en cours', { n: pendingCount })
          : unprotected.length > 0
            ? tf('{n} position(s) sans SL et/ou TP : {list}', { n: unprotected.length, list: unprotected.map((p) => `#${p.ticket} ${p.symbol}`).join(', ') })
            : tr('Toutes les positions ont SL et TP définis');

    const tickPlain =
      tickStatus === 'idle'
        ? !health
          ? tr('En attente des premières données du bot.')
          : tr('Le bot est à l’arrêt (pause ou kill-switch) : il ne lit plus les nouveaux prix, c’est normal.')
        : tickStatus === 'bad'
          ? tr('Le bot ne reçoit plus les prix du courtier : rien ne peut être analysé.')
          : tickStatus === 'warn'
            ? tr('Les derniers prix reçus sont anciens : le marché est peut-être fermé ou le flux est figé.')
            : tr('Les prix arrivent régulièrement, le bot peut analyser le marché.');
    const filterPlain =
      filterStatus === 'idle'
        ? tr('En attente des données de marché.')
        : exceeded.length > 0
          ? tr('Certains spreads sont trop larges : ces symboles sont écartés pour éviter de payer trop cher.')
          : lagExceeded
            ? tr('Les prix sont trop anciens : le bot attend des données fraîches avant d’agir.')
            : tr('Les conditions de marché (spread et fraîcheur des prix) sont acceptables.');
    const signalPlain = engineOff
      ? tr('Le moteur de signaux est éteint : aucune décision d’achat ou de vente n’est prise.')
      : latestDirectional
        ? latestDirectional.status === 'executed'
          ? tr('Un signal validé a été converti en ordre réel exécuté chez le courtier : le ticket et le prix sont visibles dans le scanner ci-dessous.')
          : tr('Un signal directionnel a été évalué mais n’a pas donné d’ordre : le motif exact (et sa traduction) est visible dans le scanner ci-dessous.')
        : scannedTotal > 0
          ? tr('Le bot scanne le marché à chaque cycle, mais aucune direction d’achat ou de vente n’a été retenue pour l’instant (marché sans direction claire ou confiance insuffisante).')
          : tr('Aucune évaluation scannée pour l’instant : le bot remplit ce journal à chaque cycle d’analyse.');
    const riskPlain = killActive
      ? tr('Le disjoncteur de sécurité est déclenché : les nouvelles entrées sont bloquées, les positions ouvertes ne sont pas touchées.')
      : health?.bot_state === 'PAUSED'
        ? tr('Le bot est en pause : il surveille mais n’ouvre pas de nouvelle position.')
        : riskGuardActive
          ? tr('Le garde-fou vérifie régulièrement que les pertes restent dans les limites : tout est normal.')
          : tr('Le garde-fou n’est pas détecté dans les agents actifs.');
    const orderPlain = !health
      ? tr('En attente des premières données du bot.')
      : !health.mt5_connected
        ? tr('Connexion au courtier coupée : impossible d’envoyer un ordre.')
        : killActive
          ? tr('Le kill-switch empêche toute nouvelle entrée.')
          : !live
            ? tr('Le bot n’est pas en mode réel (LIVE_MT5) : il n’envoie pas d’ordre.')
            : health.bot_state === 'PAUSED'
              ? tr('Le bot est en pause : aucune nouvelle entrée.')
              : !health.algo_trading_enabled
                ? tr('Le trading automatique est désactivé dans MT5 : aucun ordre ne peut partir.')
                : lastTradeLog
                  ? tr('Le bot a déjà envoyé des ordres : voir le dernier événement ci-dessous.')
                  : tr('Aucun ordre envoyé récemment : le bot attend un signal valide.');
    const levelsPlain =
      positions.length === 0
        ? tr('Aucune position ouverte à protéger pour le moment.')
        : pendingCount > 0
          ? tr('Une modification de stop loss / take profit est en cours d’application.')
          : unprotected.length > 0
            ? tr('Certaines positions n’ont pas de stop loss ou de take profit : à vérifier.')
            : tr('Toutes les positions ouvertes sont protégées par un stop loss et un take profit.');

    return [
      {
        id: 'tick',
        title: tr('Tick reçu'),
        subtitle: tr('Flux MT5'),
        status: tickStatus,
        metric: health
          ? cyclePaused
            ? tf('ticks gelés ({state}) · ping {ping} ms', {
                state: health.bot_state === 'KILL_SWITCH_ACTIVE' ? tr('kill-switch') : tr('pause'),
                ping: health.ping_ms,
              })
            : tf('lag {lag} · ping {ping} ms', { lag: formatLag(health.tick_lag_ms), ping: health.ping_ms })
          : '—',
        reason: tickReason,
        plain: tickPlain,
        simple: tr('Le bot reçoit-il les prix du marché en direct ?'),
        icon: Radio,
      },
      {
        id: 'filter',
        title: tr('Filtre Spread / Lag'),
        subtitle: tr('Contrôles pré-signal'),
        status: filterStatus,
        metric: config ? tf('limite {n} pts', { n: config.max_spread_points }) : tr('limite —'),
        reason: filterReason,
        plain: filterPlain,
        simple: tr('Les conditions sont-elles assez bonnes pour trader sans payer trop cher ?'),
        icon: Filter,
      },
      {
        id: 'signal',
        title: tr('Signaux ML / Rules'),
        subtitle: tf('Moteur {mode}', { mode: engineMode }),
        status: signalStatus,
        metric: scannedTotal > 0 ? tf('{ex} exécuté(s) / {sc} scanné(s)', { ex: executedTotal, sc: scannedTotal }) : tr('0 scan'),
        reason: signalReason,
        plain: signalPlain,
        simple: tr('Le moteur d’analyse voit-il une opportunité d’achat ou de vente assez sûre ?'),
        icon: Brain,
      },
      {
        id: 'risk',
        title: 'RiskGuard',
        subtitle: tf('Cycle ~15 s · {agent}', { agent: riskGuardActive ? tr('agent actif') : tr('agent absent') }),
        status: riskStatus,
        metric: account ? tf('DD max {max}% · Daily {daily}%', { max: account.max_drawdown_pct.toFixed(2), daily: account.daily_drawdown_pct.toFixed(2) }) : '—',
        reason: riskReason,
        plain: riskPlain,
        simple: tr('Le garde-fou autorise-t-il le bot à prendre de nouveaux risques ?'),
        icon: killActive ? ShieldAlert : ShieldCheck,
      },
      {
        id: 'order',
        title: tr('Ordre MT5'),
        subtitle: health?.execution_mode ?? '—',
        status: orderStatus,
        metric: health ? tf('ping {ping} ms · {n} position(s)', { ping: health.ping_ms, n: positions.length }) : '—',
        reason: orderReason,
        plain: orderPlain,
        simple: tr('Le bot peut-il envoyer un ordre réel au courtier et l’a-t-il déjà fait ?'),
        icon: TrendingUp,
      },
      {
        id: 'levels',
        title: 'SL / TP / trailing',
        subtitle: tr('Protection des positions'),
        status: levelsStatus,
        metric: positions.length > 0 ? tf('{p}/{n} protégée(s)', { p: positions.length - unprotected.length, n: positions.length }) : tr('0 position'),
        reason: levelsReason,
        plain: levelsPlain,
        simple: tr('Les positions ouvertes sont-elles protégées automatiquement (stop loss / take profit) ?'),
        icon: Activity,
      },
    ];
  }, [health, config, account, positions, spreadRows, scanStats, scanRecords, threshold, logs, pendingLevels, killActive, live, lang]);

  const blockers = useMemo<Array<{ key: string; title: string; detail: string }>>(() => {
    void lang;
    const out: Array<{ key: string; title: string; detail: string }> = [];
    if (!health) {
      out.push({
        key: 'no-telemetry',
        title: tr('Données du bot indisponibles'),
        detail: tr('Le dashboard n’a pas encore reçu l’état du bot (connexion WebSocket en cours). Réessayez dans quelques secondes.'),
      });
      return out;
    }
    if (!health.mt5_connected) {
      out.push({
        key: 'mt5',
        title: tr('MT5 déconnecté'),
        detail: tr('Le bot n’est plus connecté au courtier : il ne voit pas les prix et ne peut pas envoyer d’ordre.'),
      });
    }
    if (killActive) {
      out.push({
        key: 'kill',
        title: tr('Kill-switch actif'),
        detail: tr(
          'Le disjoncteur de sécurité a bloqué toutes les nouvelles entrées (les positions ouvertes ne sont pas touchées). Vérifiez la cause sur la page Risk, réinitialisez les compteurs puis cliquez sur Start.'
        ),
      });
    } else if (health.bot_state === 'PAUSED') {
      out.push({
        key: 'paused',
        title: tr('Bot en pause'),
        detail: tr('Les nouvelles entrées sont suspendues. Cliquez sur Start en haut du dashboard pour les réautoriser.'),
      });
    } else if (health.bot_state === 'DEGRADED') {
      out.push({
        key: 'degraded',
        title: tr('Mode dégradé'),
        detail: tr('La connexion ou l’état interne du bot est instable : les nouvelles entrées peuvent être bloquées jusqu’au retour à la normale.'),
      });
    }
    if (health.bot_state === 'RUNNING' && !health.algo_trading_enabled) {
      out.push({
        key: 'algo',
        title: tr('Trading automatique désactivé'),
        detail: tr('MT5 n’autorise pas les ordres automatiques (bouton Algo Trading) : le bot ne peut pas envoyer d’ordre.'),
      });
    }
    if (health.execution_mode !== 'LIVE_MT5') {
      out.push({
        key: 'mode',
        title: tf('Mode {mode}', { mode: health.execution_mode }),
        detail: tr('Le bot n’est pas en exécution réelle LIVE_MT5 : il n’envoie pas d’ordre au courtier.'),
      });
    }
    if (!config) {
      out.push({
        key: 'config',
        title: tr('Configuration non chargée'),
        detail: tr('Les seuils et limites ne sont pas encore disponibles : impossible de vérifier les filtres.'),
      });
      return out;
    }
    const engineMode = config.signal_engine_mode ?? '—';
    if (engineMode === 'OFF') {
      out.push({
        key: 'engine',
        title: tr('Moteur de signaux éteint'),
        detail: tr('Le moteur ML/Rules est désactivé (OFF) : aucune opportunité d’achat ou de vente n’est calculée.'),
      });
    }
    const exceeded = spreadRows.filter((r) => r.exceeded);
    if (exceeded.length > 0) {
      out.push({
        key: 'spread',
        title: tf('Spread trop large ({n} symbole{s})', { n: exceeded.length, s: exceeded.length > 1 ? 's' : '' }),
        detail: tf('Le coût d’entrée dépasse la limite sur {list} : ces symboles sont ignorés tant que le spread reste élevé.', {
          list: exceeded.map((r) => `${r.symbol} (${r.spread}/${r.limit} pts)`).join(', '),
        }),
      });
    }
    const cyclePaused = health.bot_state === 'PAUSED' || health.bot_state === 'KILL_SWITCH_ACTIVE';
    if (!cyclePaused && health.tick_lag_ms > 5000) {
      out.push({
        key: 'lag',
        title: tr('Prix trop anciens (lag)'),
        detail: tf('Le dernier tick reçu date de {lag} : le marché est peut-être fermé ou le flux figé.', { lag: formatLag(health.tick_lag_ms) }),
      });
    }
    if (engineMode !== 'OFF') {
      if (scanRecords.length === 0) {
        out.push({
          key: 'scan-empty',
          title: tr('Aucune évaluation scannée pour l’instant'),
          detail: tr('Le scanner n’a encore reçu aucune décision du bot (premier cycle en cours ou bot arrêté). Le journal des décisions se remplit à chaque cycle d’analyse.'),
        });
      } else {
        const nonExecuted = scanWindow.filter((r) => r.status !== 'executed');
        if (nonExecuted.length > 0 && !scanWindow.some((r) => r.status === 'executed')) {
          const counts = new Map<string, number>();
          nonExecuted.forEach((r) => counts.set(r.reason_code, (counts.get(r.reason_code) ?? 0) + 1));
          const [topCode, topCount] = Array.from(counts.entries()).sort((a, b) => b[1] - a[1])[0];
          const lastExec = scanStats?.last_execution ?? null;
          const scanThreshold = scanRecords.find((r) => r.side)?.threshold ?? threshold;
          const thresholdText =
            topCode === 'ml_confidence_low' && scanThreshold !== null
              ? tf(' Seuil de confiance configuré : {p}% (probabilité directionnelle du modèle ML).', { p: (scanThreshold * 100).toFixed(0) })
              : '';
          out.push({
            key: 'scan',
            title: tf('{title} ({n}/{total} derniers scans)', { title: reasonTitle(topCode), n: topCount, total: scanWindow.length }),
            detail: tf('{plain}{thr} Motif technique : {code}. {last}', {
              plain: reasonPlain(topCode),
              thr: thresholdText,
              code: topCode,
              last: lastExec
                ? tf('Dernier ordre réellement exécuté : ticket #{ticket} {side} {symbol} {vol} lot(s), {ago}.', {
                    ticket: lastExec.ticket,
                    side: lastExec.side,
                    symbol: lastExec.symbol,
                    vol: lastExec.volume ?? '—',
                    ago: agoLabel(lastExec.ts),
                  })
                : tr('Aucun ordre exécuté depuis le démarrage du suivi : chaque tentative et son motif réel sont visibles dans le Scanner ci-dessous.'),
            }),
          });
        }
      }
    }
    const maxPos = config.max_open_positions_auto && config.symbols?.length ? config.symbols.length * 3 : config.max_open_positions;
    if (positions.length >= maxPos) {
      out.push({
        key: 'maxpos',
        title: tr('Limite de positions atteinte'),
        detail: tf('{n}/{max} positions ouvertes : le bot ne peut pas en ouvrir davantage tant que certaines ne sont pas fermées.', { n: positions.length, max: maxPos }),
      });
    }
    const lots = positions.reduce((s, p) => s + p.volume_lots, 0);
    if (config.max_total_lots > 0 && lots >= config.max_total_lots) {
      out.push({
        key: 'lots',
        title: tr('Limite de lots atteinte'),
        detail: tf('{lots}/{max} lots utilisés : l’exposition maximale est atteinte.', { lots: lots.toFixed(2), max: config.max_total_lots }),
      });
    }
    if (account && config.max_margin_usage_pct > 0 && account.margin_usage_pct >= config.max_margin_usage_pct) {
      out.push({
        key: 'margin',
        title: tr('Limite de marge atteinte'),
        detail: tf('{used}% de la marge utilisée (plafond {cap}%) : le bot évite d’ouvrir de nouvelles positions.', {
          used: account.margin_usage_pct.toFixed(2),
          cap: config.max_margin_usage_pct.toFixed(1),
        }),
      });
    }
    return out;
  }, [health, config, killActive, spreadRows, scanRecords, scanStats, scanWindow, threshold, positions, account, lang]);

  const summary = useMemo<{ title: string; text: string; tone: 'ok' | 'warn' | 'bad' | 'idle' }>(() => {
    void lang;
    if (!health) {
      return {
        title: tr('Connexion au bot en cours…'),
        text: tr('Le dashboard attend les premières données du bot. Patientez quelques secondes.'),
        tone: 'idle',
      };
    }
    if (killActive) {
      return {
        title: tr('Le bot est à l’arrêt d’urgence (kill-switch)'),
        text: tr(
          'Aucune nouvelle position ne sera ouverte. Les positions déjà ouvertes restent chez le courtier et ne sont ni fermées ni modifiées automatiquement. Pour reprendre : vérifiez la cause sur la page Risk, remettez les compteurs à zéro puis cliquez sur Start.'
        ),
        tone: 'bad',
      };
    }
    if (health.bot_state === 'PAUSED') {
      return {
        title: tr('Le bot est en pause'),
        text: tr('Il continue de surveiller le marché et de protéger les positions existantes, mais n’ouvre aucune nouvelle position. Cliquez sur Start pour reprendre les entrées.'),
        tone: 'warn',
      };
    }
    if (health.bot_state === 'DEGRADED') {
      return {
        title: tr('Le bot est en mode dégradé'),
        text: tr('La connexion ou l’état interne est instable : les nouvelles entrées peuvent être bloquées jusqu’au retour à la normale.'),
        tone: 'bad',
      };
    }
    if (blockers.length === 0) {
      return {
        title: tr('Le bot est en marche et prêt à trader'),
        text: tr('Toutes les étapes de la chaîne sont au vert : le bot ouvrira une position dès qu’un signal valide passera les filtres et le RiskGuard.'),
        tone: 'ok',
      };
    }
    return {
      title: tr('Le bot est en marche, mais un point empêche une nouvelle entrée'),
      text: tf('{n} point(s) de blocage détecté(s) ci-dessous. Le bot continue de surveiller le marché et agira dès que ces conditions seront levées.', { n: blockers.length }),
      tone: 'warn',
    };
  }, [health, killActive, blockers, lang]);

  const lastError = logs.find((l) => l.level === 'ERROR');

  // --- Monitoring & gestion (premier plan) ---
  const magic = config?.magic_number;
  const isBotPos = (p: (typeof positions)[number]) => Boolean(magic != null && p.magic_number === magic);
  const quickPositions = useMemo(
    () => [...positions].sort((a, b) => Math.abs(b.profit_raw) - Math.abs(a.profit_raw)).slice(0, 6),
    [positions]
  );
  const totalLots = positions.reduce((s, p) => s + p.volume_lots, 0);
  const unprotectedPositions = positions.filter((p) => !(p.sl > 0) || !(p.tp > 0));
  const floatingPnl = account?.floating_pnl_raw ?? positions.reduce((s, p) => s + p.profit_raw, 0);
  const dailyDd = account?.daily_drawdown_pct ?? null;
  const maxDd = account?.max_drawdown_pct ?? null;
  const dailyThreshold = config?.max_daily_loss_pct ?? null;
  const maxThreshold = config?.max_drawdown_pct ?? null;
  const marginUsage = account?.margin_usage_pct ?? null;
  const marginThreshold = config?.max_margin_usage_pct ?? null;

  const goChart = (symbol: string) => {
    setSelectedSymbol(symbol);
    setActiveView('cockpit');
  };

  const stateChipCls =
    health?.bot_state === 'RUNNING'
      ? 'text-ok bg-ok/10 border-ok/25'
      : health?.bot_state === 'KILL_SWITCH_ACTIVE' || health?.bot_state === 'DEGRADED'
        ? 'text-bad bg-bad/15 border-bad/35'
        : 'text-warn bg-warn/10 border-warn/25';

  return (
    <div className="h-full overflow-y-auto scrollbar-thin p-3 space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap px-0.5">
        <div className="flex items-center gap-1.5 flex-wrap text-[10.5px] text-mut min-w-0">
          <span className="font-semibold uppercase tracking-wider text-dim">Analyse &amp; Exécution</span>
          <span className="text-dim hidden sm:inline">·</span>
          <span className="hidden sm:inline">{tr('Décisions réelles du scanner, chaîne d’exécution et monitoring des positions')}</span>
        </div>
        <SectionControls ids={EXEC_SECTION_IDS} />
      </div>

      {/* 1. Scanner — décisions réelles (premier plan) */}
      <CollapsibleSection
        id="exec-scanner"
        headingLevel={1}
        icon={ListFilter}
        title={tr('Scanner — décisions réelles : exécuté / rejeté / bloqué / échoué')}
        defaultOpen
        badge={
          <span className="text-[10px] font-mono text-mut">
            {filteredScans.length} / {scanRecords.length}
          </span>
        }
        actions={
          <>
            <select value={scanSymbol} onChange={(e) => setScanSymbol(e.target.value)} className="select-dark h-6 text-[10.5px] font-mono" title={tr('Filtrer par symbole')}>
              <option value="ALL">{tr('Tous symboles')}</option>
              {scanSymbols.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <div className="flex items-center gap-1 flex-wrap">
              {([
                ['ALL', 'Tous'],
                ['executed', 'Exécutés'],
                ['rejected', 'Rejetés'],
                ['blocked', 'Bloqués'],
                ['failed', 'Échoués'],
              ] as Array<['ALL' | ScanStatus, string]>).map(([val, label]) => (
                <button
                  key={val}
                  type="button"
                  onClick={() => setScanStatus(val)}
                  className={cn(
                    'h-6 rounded-md border px-2 text-[10px] font-mono transition-colors cursor-pointer',
                    scanStatus === val ? 'border-acc/50 bg-acc/15 text-acc' : 'border-line bg-panel text-mut hover:text-txt'
                  )}
                >
                  {tr(label)}
                </button>
              ))}
            </div>
          </>
        }
        bodyClassName="p-3 space-y-3"
      >
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
          {[
            { key: 'scanned', label: 'Évaluations scannées', value: scanTotals.scanned, cls: 'text-txt' },
            { key: 'signals', label: 'Signaux directionnels', value: scanTotals.signals, cls: 'text-acc' },
            { key: 'executed', label: 'Exécutés (ordres réels)', value: scanTotals.executed, cls: 'text-ok' },
            { key: 'rejected', label: 'Rejetés', value: scanTotals.rejected, cls: 'text-warn' },
            { key: 'blocked', label: 'Bloqués', value: scanTotals.blocked, cls: 'text-orange-400' },
            { key: 'failed', label: 'Échoués', value: scanTotals.failed, cls: 'text-bad' },
          ].map((k) => (
            <div key={k.key} className="rounded-lg border border-line bg-panel/60 px-2.5 py-2">
              <div className="text-[9.5px] uppercase tracking-wider text-dim leading-tight">{tr(k.label)}</div>
              <div className={cn('mt-1 text-lg font-semibold tabular-nums font-mono', k.cls)}>{k.value}</div>
            </div>
          ))}
        </div>

        <div
          className={cn(
            'rounded-lg border px-3 py-2 text-[11px] leading-relaxed',
            scanStats?.last_execution ? 'border-ok/30 bg-ok/[0.06] text-txt/90' : 'border-line bg-panel/50 text-mut'
          )}
        >
          {scanStats?.last_execution ? (
            <span>
              <span className="text-ok font-semibold">{tr('Dernier ordre réellement exécuté :')}</span> {tr('ticket')}{' '}
              <span className="font-mono text-ok">#{scanStats.last_execution.ticket}</span> · {scanStats.last_execution.side} {scanStats.last_execution.symbol} ·{' '}
              {tr('volume')} <span className="font-mono">{scanStats.last_execution.volume ?? '—'}</span> · {tr('prix')}{' '}
              <span className="font-mono">{scanStats.last_execution.price ?? '—'}</span> · {formatUtcDateTime(scanStats.last_execution.ts * 1000)} (
              {agoLabel(scanStats.last_execution.ts)}) — {tr('position ouverte chez le courtier.')}
            </span>
          ) : (
            <span>
              {tr('Aucun ordre exécuté depuis le démarrage du suivi : chaque cycle est journalisé ci-dessous avec son motif réel (rejeté / bloqué / échoué), et chaque exécution éventuelle fera apparaître son ticket, son volume et son prix.')}
            </span>
          )}
        </div>

        {topScanReasons.length > 0 && (
          <div className="rounded-lg border border-line bg-panel/50 p-2.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-dim mb-1.5">
              {tf('Principaux motifs sur les {n} derniers scans (hors exécutés)', { n: scanWindow.length })}
            </div>
            <div className="space-y-1.5">
              {topScanReasons.map((r) => (
                <div key={r.code} className="flex items-center gap-2">
                  <span className="w-[150px] shrink-0 font-mono text-[10px] text-acc/90 truncate" title={r.code}>
                    {r.code}
                  </span>
                  <div className="flex-1 h-2 rounded bg-white/[0.05] overflow-hidden">
                    <div className="h-full rounded bg-warn/70" style={{ width: `${Math.max(2, r.pct)}%` }} />
                  </div>
                  <span className="w-[86px] shrink-0 text-right font-mono text-[10px] text-mut tabular-nums">
                    {r.count} · {r.pct}%
                  </span>
                  <span className="hidden xl:block w-[300px] shrink-0 text-[10px] text-mut truncate" title={reasonPlain(r.code)}>
                    {reasonPlain(r.code)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="overflow-auto max-h-[440px] scrollbar-thin rounded-lg border border-line">
          <table className="w-full min-w-[980px] text-[11px]">
            <thead className="sticky top-0 z-10 bg-card">
              <tr className="text-[9.5px] uppercase tracking-wider text-dim border-b border-line bg-card">
                <th className="text-left font-medium px-3 py-1.5">{tr('Heure UTC')}</th>
                <th className="text-left font-medium px-2 py-1.5">{tr('Symbole')}</th>
                <th className="text-left font-medium px-2 py-1.5">{tr('Sens')}</th>
                <th className="text-right font-medium px-2 py-1.5" title={tr('Probabilité directionnelle du modèle ML face au seuil configuré')}>
                  {tr('Proba ML / seuil')}
                </th>
                <th className="text-left font-medium px-2 py-1.5">{tr('Statut')}</th>
                <th className="text-left font-medium px-2 py-1.5">{tr('Motif (code + traduction)')}</th>
                <th className="text-left font-medium px-2 py-1.5">{tr('Détail technique')}</th>
                <th className="text-left font-medium px-2 py-1.5">{tr('Ticket / volume / prix')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/60">
              {filteredScans.length === 0 && (
                <tr>
                  <td colSpan={8} className="px-3 py-4 text-center text-dim font-sans">
                    {scanRecords.length === 0
                      ? tr('Aucune évaluation enregistrée par le scanner pour l’instant : le bot remplit ce journal à chaque cycle d’analyse (toutes les 5 s environ).')
                      : tr('Aucune décision ne correspond aux filtres sélectionnés.')}
                  </td>
                </tr>
              )}
              {filteredScans.slice(0, 150).map((r) => {
                const st = SCAN_STATUS_UI[r.status] ?? SCAN_STATUS_UI.rejected;
                const StIcon = st.icon;
                const probaText =
                  r.direction_proba !== null ? `${(r.direction_proba * 100).toFixed(1)}% / ${(r.threshold * 100).toFixed(0)}%` : '—';
                const probaOk = r.direction_proba !== null && r.direction_proba >= r.threshold;
                return (
                  <tr key={r.id} className="hover:bg-white/[0.02] align-top">
                    <td className="px-3 py-1.5 text-mut whitespace-nowrap font-mono">{formatUtcDateTime(r.ts * 1000).replace(' UTC', '')}</td>
                    <td className="px-2 py-1.5 text-txt font-mono whitespace-nowrap">{r.symbol}</td>
                    <td className="px-2 py-1.5">
                      {r.side ? (
                        <span
                          className={cn(
                            'text-[9.5px] font-bold px-1.5 py-0.5 rounded font-mono',
                            r.side === 'BUY' ? 'bg-ok/15 text-ok' : 'bg-bad/15 text-bad'
                          )}
                        >
                          {r.side}
                        </span>
                      ) : (
                        <span className="text-dim">—</span>
                      )}
                    </td>
                    <td
                      className={cn(
                        'px-2 py-1.5 text-right tabular-nums font-mono whitespace-nowrap',
                        r.direction_proba === null ? 'text-dim' : probaOk ? 'text-ok' : 'text-warn'
                      )}
                    >
                      {probaText}
                    </td>
                    <td className="px-2 py-1.5 whitespace-nowrap">
                      <span className={cn('inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[9.5px] font-semibold', st.badge)}>
                        <StIcon className="w-3 h-3" />
                        {tr(st.label)}
                      </span>
                    </td>
                    <td className="px-2 py-1.5 min-w-[220px]">
                      <div className="font-mono text-[10px] text-acc/90">{r.reason_code}</div>
                      <div className="text-[10.5px] text-txt/85 leading-snug">{reasonPlain(r.reason_code)}</div>
                    </td>
                    <td className="px-2 py-1.5 min-w-[170px] max-w-[280px]">
                      <div className="font-mono text-[9.5px] text-mut break-words leading-snug" title={r.detail}>
                        {r.detail || '—'}
                      </div>
                    </td>
                    <td className="px-2 py-1.5 font-mono text-[10px] whitespace-nowrap">
                      {r.ticket ? (
                        <div>
                          <div className="text-ok">#{r.ticket}</div>
                          <div className="text-mut">
                            {r.volume ?? '—'} lot · {r.price ?? '—'}
                          </div>
                        </div>
                      ) : (
                        <span className="text-dim">—</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="text-[9.5px] text-dim leading-relaxed">
          {tr('Source temps réel : journal structuré du backend (GET /api/scanner + topic WebSocket « scan »), mis à jour à chaque cycle d’analyse. « Exécuté » = ordre accepté et rempli chez le courtier (ticket/volume/prix réels) ; « Rejeté » = signal ou règle de risque refusé avant envoi ; « Bloqué » = règle d’attente (cooldown, réconciliation, une entrée par bougie, pause) ; « Échoué » = tentative d’ordre en erreur ou issue incertaine.')}
        </div>
      </CollapsibleSection>

      {/* 2. Chaîne d'exécution — pipeline de décision */}
      <CollapsibleSection
        id="exec-pipeline"
        headingLevel={2}
        icon={Activity}
        title={tr("Chaîne d'exécution — pipeline de décision")}
        defaultOpen
        meta={<span className="text-[10px] font-mono text-dim hidden lg:inline">{tr('Statuts dérivés de /api/state, /api/config, ticks WS et logs streamés')}</span>}
        bodyClassName="p-3"
      >
        <div className="grid grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6 gap-2">
          {nodes.map((node, idx) => {
            const Icon = node.icon;
            const ui = STATUS_UI[node.status];
            return (
              <div key={node.id} className={cn('relative rounded-lg border bg-panel/70 p-2.5', ui.border)} title={node.reason}>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <Icon className={cn('w-4 h-4 shrink-0', ui.text)} />
                    <span className="text-[11px] font-semibold text-txt truncate">
                      <span className="text-dim font-mono mr-1">{idx + 1}.</span>
                      {node.title}
                    </span>
                  </div>
                  <span className="relative inline-flex w-2 h-2 shrink-0">
                    <span className={cn('w-2 h-2 rounded-full animate-dot-pulse', ui.dot)} />
                  </span>
                </div>
                <div className="mt-1 text-[9.5px] uppercase tracking-wider text-dim">{node.subtitle}</div>
                <div className={cn('mt-1.5 text-[10.5px] font-mono tabular-nums truncate', ui.text)} title={node.metric}>
                  {node.metric}
                </div>
                <div className="mt-1 text-[10px] text-mut leading-snug line-clamp-3" title={node.reason}>
                  {node.reason}
                </div>
                <div className="mt-1 text-[9.5px] text-dim leading-snug line-clamp-2" title={node.simple}>
                  {node.simple}
                </div>
                <div
                  className="mt-1.5 rounded-md border border-line/70 bg-white/[0.025] px-1.5 py-1 text-[10px] text-txt/85 leading-snug"
                  title={node.plain}
                >
                  <span className="text-acc font-medium">{tr('En clair :')} </span>
                  {node.plain}
                </div>
                <div className="mt-1.5 inline-flex items-center gap-1 text-[9px] font-mono">
                  {node.status === 'ok' ? (
                    <CheckCircle2 className={cn('w-3 h-3', ui.text)} />
                  ) : node.status === 'idle' ? (
                    <span className="w-3 h-3 rounded-full border border-dim inline-block" />
                  ) : (
                    <XCircle className={cn('w-3 h-3', ui.text)} />
                  )}
                  <span className={ui.text}>{tr(ui.label)}</span>
                </div>
              </div>
            );
          })}
        </div>

        <div className="mt-3 grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div className="rounded-lg border border-line bg-panel/50 p-2.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-dim mb-1.5">{tr('Spreads courants vs limites')}</div>
            <div className="flex flex-wrap gap-1.5">
              {spreadRows.length === 0 && <span className="text-[10.5px] text-dim">{tr('Aucun tick spread reçu.')}</span>}
              {spreadRows.map((r) => (
                <span
                  key={r.symbol}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[10px] font-mono',
                    r.exceeded ? 'border-bad/40 bg-bad/10 text-bad' : r.spread === null ? 'border-line text-dim' : 'border-line bg-card/60 text-mut'
                  )}
                  title={tf('{symbol} : spread {spread} pts{limit}', {
                    symbol: r.symbol,
                    spread: r.spread ?? '—',
                    limit: r.limit !== null ? tf(' / limite {n} pts', { n: r.limit }) : '',
                  })}
                >
                  <span className="text-txt">{r.symbol}</span>
                  <span className="tabular-nums">{r.spread !== null ? `${r.spread} pts` : '—'}</span>
                  {r.limit !== null && <span className="text-dim">/ {r.limit}</span>}
                </span>
              ))}
            </div>
          </div>
          <div className="rounded-lg border border-line bg-panel/50 p-2.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-dim mb-1.5">{tr('Dernière erreur / rejet journalisé')}</div>
            {lastError ? (
              <div className="text-[10.5px] font-mono text-bad/90 break-words">
                <span className="text-dim">{formatUtcDateTime(lastError.timestamp)}</span> · {lastError.source} — {lastError.message}
              </div>
            ) : (
              <div className="text-[10.5px] text-dim">{tr('Aucune ligne ERROR dans les logs chargés.')}</div>
            )}
          </div>
        </div>

        <div className="mt-3 rounded-lg border border-acc/25 bg-acc/[0.05] px-2.5 py-1.5 text-[10.5px] text-mut leading-relaxed">
          <span className="text-acc font-medium">{tr('Traçabilité des décisions :')}</span>{' '}
          {tr('chaque évaluation de symbole est enregistrée par le backend avec son issue réelle —')}{' '}
          <span className="text-ok">{tr('exécuté')}</span> {tr('(ticket, volume et prix du courtier),')}{' '}
          <span className="text-warn">{tr('rejeté')}</span> {tr('(signal ou règle de risque),')}{' '}
          <span className="text-orange-400">{tr('bloqué')}</span> {tr('(cooldown, réconciliation, une entrée par bougie, pause) ou')}{' '}
          <span className="text-bad">{tr('échoué')}</span>{' '}
          {tr('(erreur/issue incertaine). Elle est exposée par')} <span className="font-mono">GET /api/scanner</span> {tr('et les topics WebSocket')}{' '}
          <span className="font-mono">scanner</span> / <span className="font-mono">scan</span>
          {tr(', puis affichée dans le Scanner ci-dessus. La latence de bout en bout de l’envoi d’ordre (aller-retour réseau au tick près) et l’état du trailing restent, eux, non exposés par l’API.')}
        </div>
      </CollapsibleSection>

      {/* 3. Monitoring & gestion — premier plan trading */}
      <CollapsibleSection
        id="exec-monitoring"
        headingLevel={2}
        icon={Briefcase}
        title={tr('Monitoring & gestion — état du bot, risque et positions')}
        defaultOpen
        badge={
          <span
            className={cn(
              'chip font-mono text-[10px]',
              positions.length > 0 && unprotectedPositions.length > 0 ? 'text-warn border-warn/30 bg-warn/10' : 'text-mut'
            )}
            title={tr('Positions ouvertes et protection SL/TP')}
          >
            {tf('{n} position(s)', { n: positions.length })}
            {positions.length > 0
              ? ` · ${tf('{p}/{n} protégée(s)', { p: positions.length - unprotectedPositions.length, n: positions.length })}`
              : ''}
          </span>
        }
        actions={
          <>
            <button
              type="button"
              onClick={() => setActiveView('positions')}
              className="btn-ghost h-6 px-2 text-[10.5px]"
              title={tr('Ouvrir la page Positions (filtres, tri, détail)')}
            >
              Positions <ArrowRight className="w-3 h-3" />
            </button>
            <button
              type="button"
              onClick={() => setActiveView('cockpit')}
              className="btn-ghost h-6 px-2 text-[10.5px]"
              title={tr('Ouvrir le Cockpit (graphique + panneau Positions pour clôturer / gérer)')}
            >
              Cockpit <ArrowRight className="w-3 h-3" />
            </button>
            <button
              type="button"
              onClick={() => setActiveView('risk')}
              className="btn-ghost h-6 px-2 text-[10.5px]"
              title={tr('Ouvrir Risk Management (jauges, réinitialisation des compteurs)')}
            >
              Risk <ArrowRight className="w-3 h-3" />
            </button>
          </>
        }
        bodyClassName="p-3 space-y-3"
      >
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
          <div
            className={cn(
              'rounded-lg border p-3',
              summary.tone === 'ok'
                ? 'border-ok/30 bg-ok/[0.07]'
                : summary.tone === 'bad'
                  ? 'border-bad/35 bg-bad/[0.08]'
                  : summary.tone === 'warn'
                    ? 'border-warn/30 bg-warn/[0.06]'
                    : 'border-line bg-panel/60'
            )}
          >
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div
                className={cn(
                  'text-sm font-semibold',
                  summary.tone === 'ok'
                    ? 'text-ok'
                    : summary.tone === 'bad'
                      ? 'text-bad'
                      : summary.tone === 'warn'
                        ? 'text-warn'
                        : 'text-txt'
                )}
              >
                {summary.title}
              </div>
              <span className={cn('chip font-mono text-[10px]', stateChipCls)} title={tf('État du bot : {state}', { state: health?.bot_state ?? tr('inconnu') })}>
                <span
                  className={cn(
                    'w-1.5 h-1.5 rounded-full',
                    health?.bot_state === 'RUNNING'
                      ? 'bg-ok'
                      : health?.bot_state === 'KILL_SWITCH_ACTIVE' || health?.bot_state === 'DEGRADED'
                        ? 'bg-bad animate-dot-pulse'
                        : 'bg-warn'
                  )}
                />
                {health?.bot_state ?? '—'}
              </span>
            </div>
            <p className="mt-1 text-[11.5px] text-txt/85 leading-relaxed">{summary.text}</p>
            <div className="mt-2 flex items-center gap-1.5 flex-wrap text-[10px] font-mono text-mut">
              <span className="chip text-[10px] font-mono">{tr('Mode')} {health?.execution_mode ?? '—'}</span>
              {killActive && (
                <span className="chip text-[10px] font-mono text-bad border-bad/35 bg-bad/10">{tr('Kill-switch actif — entrées bloquées, positions inchangées')}</span>
              )}
              {health && !health.algo_trading_enabled && (
                <span className="chip text-[10px] font-mono text-warn border-warn/30 bg-warn/10">{tr('Algo trading MT5 désactivé')}</span>
              )}
            </div>
          </div>

          <div className="rounded-lg border border-line bg-panel/50 p-3">
            <h3 className="text-[10px] font-semibold uppercase tracking-wider text-dim">
              {tr('Pourquoi le bot n’ouvre-t-il pas de nouvelle position en ce moment ?')}
            </h3>
            {blockers.length === 0 ? (
              <div className="mt-2 flex items-start gap-2 rounded-md border border-ok/30 bg-ok/[0.06] p-2.5 text-[11px] text-txt/90 leading-relaxed">
                <CheckCircle2 className="w-4 h-4 text-ok shrink-0 mt-0.5" />
                <span>
                  {tr('Rien ne bloque actuellement : le bot est autorisé à ouvrir une position dès qu’un signal valide apparaît. S’il n’ouvre rien, c’est simplement que les conditions de marché ou le niveau de confiance ne sont pas encore réunis.')}
                </span>
              </div>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {blockers.map((b, i) => (
                  <li key={b.key} className="rounded-md border border-warn/25 bg-warn/[0.04] p-2">
                    <div className="flex items-center gap-1.5 text-[11px] font-semibold text-warn">
                      <span className="font-mono text-[10px] text-dim">{i + 1}.</span>
                      {b.title}
                    </div>
                    <div className="mt-0.5 text-[11px] text-txt/85 leading-snug">{b.detail}</div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2">
          <MonitorTile
            label={tr('Équité')}
            value={account ? `${account.equity_raw.toFixed(2)} ${account.currency}` : '—'}
            sub={account ? `${tr('Balance')} ${account.balance_raw.toFixed(2)} ${account.currency}` : tr('Compte indisponible')}
            tone="acc"
            title={tr('Équité et balance réelles du compte')}
          />
          <MonitorTile
            label={tr('PnL flottant')}
            value={account ? `${formatSigned(floatingPnl)} ${account.currency}` : formatSigned(floatingPnl)}
            sub={tf('{n} pos. · {lots} lot(s)', { n: positions.length, lots: totalLots.toFixed(2) })}
            tone={floatingPnl > 0 ? 'ok' : floatingPnl < 0 ? 'bad' : 'neutral'}
            title={tr('Somme du PnL flottant des positions ouvertes')}
          />
          <MonitorTile
            label={tr('PnL jour')}
            value={account ? `${formatSigned(account.daily_pnl_raw)} ${account.currency}` : '—'}
            sub={account ? `${formatSigned(account.daily_pnl_standard)} std` : '—'}
            tone={account ? (account.daily_pnl_raw > 0 ? 'ok' : account.daily_pnl_raw < 0 ? 'bad' : 'neutral') : 'neutral'}
            title={tr("Variation depuis l'ancrage de début de journée (UTC)")}
          />
          <MonitorTile
            label="Daily DD"
            value={dailyDd !== null ? `${dailyDd.toFixed(2)}%` : '—'}
            sub={
              dailyDd === 0 && account && account.daily_pnl_raw > 0
                ? tf('Seuil {thr} · équité > départ', { thr: dailyThreshold !== null ? `${dailyThreshold.toFixed(1)}%` : '—' })
                : tf('Seuil {thr}', { thr: dailyThreshold !== null ? `${dailyThreshold.toFixed(1)}%` : '—' })
            }
            tone={ddTone(dailyDd, dailyThreshold)}
            title={tr("Daily DD = perte depuis l'équité de début de journée (UTC) vs MAX_DAILY_LOSS_PCT. Reste à 0 % tant que l'équité est au-dessus du départ ; le Max DD, lui, se mesure depuis le pic intrajournalier.")}
          />
          <MonitorTile
            label={tr('Drawdown max')}
            value={maxDd !== null ? `${maxDd.toFixed(2)}%` : '—'}
            sub={tf('Seuil {thr}', { thr: maxThreshold !== null ? `${maxThreshold.toFixed(1)}%` : '—' })}
            tone={ddTone(maxDd, maxThreshold)}
            title={tr("Max DD = drawdown peak-to-valley depuis le pic d'équité intrajournalier vs MAX_DRAWDOWN_PCT")}
          />
          <MonitorTile
            label={tr('Marge utilisée')}
            value={marginUsage !== null ? `${marginUsage.toFixed(2)}%` : '—'}
            sub={tf('Seuil {thr}', { thr: marginThreshold !== null ? `${marginThreshold.toFixed(1)}%` : '—' })}
            tone={ddTone(marginUsage, marginThreshold)}
            title={tr('Usage de marge vs max_margin_usage_pct')}
          />
        </div>

        <div className="rounded-lg border border-line bg-panel/50 overflow-hidden">
          <div className="flex items-center justify-between gap-2 flex-wrap px-2.5 py-2 border-b border-line/70">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-dim">{tr('Positions ouvertes — gestion rapide')}</span>
              <span className="font-mono text-[10.5px] text-mut">
                {tf('{n} pos. · {lots} lot(s)', { n: positions.length, lots: totalLots.toFixed(2) })}
              </span>
              {unprotectedPositions.length > 0 && (
                <span className="chip font-mono text-[10px] text-warn border-warn/30 bg-warn/10" title={unprotectedPositions.map((p) => `#${p.ticket} ${p.symbol}`).join(', ')}>
                  {tf('{n} sans SL et/ou TP', { n: unprotectedPositions.length })}
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => setActiveView('cockpit')}
              className="btn-ghost h-6 px-2 text-[10.5px]"
              title={tr('Clôturer une position depuis le panneau Positions du Cockpit')}
            >
              {tr('Gérer / clôturer sur le Cockpit')} <ArrowRight className="w-3 h-3" />
            </button>
          </div>
          {positions.length === 0 ? (
            <div className="px-3 py-4 text-center text-[11px] text-dim">{tr('Aucune position ouverte pour le moment.')}</div>
          ) : (
            <div className="overflow-x-auto scrollbar-thin">
              <table className="w-full min-w-[640px] text-[11px]">
                <thead>
                  <tr className="text-[9.5px] uppercase tracking-wider text-dim border-b border-line bg-panel/40">
                    <th className="text-left font-medium px-2.5 py-1.5">{tr('Symbole / ticket')}</th>
                    <th className="text-left font-medium px-2 py-1.5">{tr('Sens')}</th>
                    <th className="text-right font-medium px-2 py-1.5">{tr('Volume')}</th>
                    <th className="text-right font-medium px-2 py-1.5">{tr('PnL flottant')}</th>
                    <th className="text-left font-medium px-2 py-1.5">{tr('Protection SL / TP')}</th>
                    <th className="text-right font-medium px-2 py-1.5">{tr('Graphique')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60 font-mono">
                  {quickPositions.map((pos) => (
                    <tr key={pos.ticket} className="hover:bg-white/[0.02] align-middle">
                      <td className="px-2.5 py-1.5 whitespace-nowrap">
                        <span className="text-[11px] font-semibold text-txt">{pos.symbol}</span>
                        <span className="ml-1.5 text-[9.5px] text-dim">
                          #{pos.ticket}
                          {isBotPos(pos) ? '' : ` · ${tr('manuel')}`}
                        </span>
                      </td>
                      <td className="px-2 py-1.5">
                        <span
                          className={cn(
                            'text-[9.5px] font-bold px-1.5 py-0.5 rounded',
                            pos.side === 'BUY' ? 'bg-ok/15 text-ok' : 'bg-bad/15 text-bad'
                          )}
                        >
                          {pos.side}
                        </span>
                      </td>
                      <td className="px-2 py-1.5 text-right text-mut tabular-nums whitespace-nowrap">{pos.volume_lots.toFixed(2)}</td>
                      <td
                        className={cn(
                          'px-2 py-1.5 text-right tabular-nums whitespace-nowrap font-semibold',
                          pos.profit_raw > 0 ? 'text-ok' : pos.profit_raw < 0 ? 'text-bad' : 'text-txt'
                        )}
                      >
                        {formatSigned(pos.profit_raw)}
                      </td>
                      <td className="px-2 py-1.5 whitespace-nowrap">
                        {pos.sl > 0 && pos.tp > 0 ? (
                          <span className="text-[10px] text-ok">SL + TP</span>
                        ) : (
                          <span className="text-[10px] text-warn">
                            {pos.sl > 0 ? tr('TP manquant') : pos.tp > 0 ? tr('SL manquant') : tr('SL + TP manquants')}
                          </span>
                        )}
                      </td>
                      <td className="px-2 py-1.5 text-right whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => goChart(pos.symbol)}
                          className="inline-flex items-center gap-1 rounded border border-line px-1.5 h-6 text-[10px] text-mut hover:text-txt hover:border-lineStrong transition-colors font-sans"
                          title={tf('Afficher {symbol} sur le Cockpit', { symbol: pos.symbol })}
                        >
                          <LineChart className="w-3 h-3" /> Graph
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {positions.length > quickPositions.length && (
                <div className="px-2.5 py-1.5 text-[10px] text-dim border-t border-line/60">
                  {tf('+ {n} autre(s) position(s) (les 6 plus fortes variations de PnL sont affichées) —', { n: positions.length - quickPositions.length })}{' '}
                  <button type="button" className="text-acc hover:underline" onClick={() => setActiveView('positions')}>
                    {tr('voir toutes les positions')}
                  </button>
                  .
                </div>
              )}
            </div>
          )}
        </div>
      </CollapsibleSection>

      {/* 4. En clair — pédagogie (replié par défaut) */}
      <CollapsibleSection
        id="exec-plain"
        headingLevel={2}
        icon={Lightbulb}
        title={tr('En clair — comprendre ce que fait le bot')}
        defaultOpen={false}
        meta={<span className="text-[10px] text-dim hidden sm:inline">{tr('Explications simples, sans jargon')}</span>}
        bodyClassName="p-3 space-y-3"
      >
        <div className="rounded-lg border border-line bg-panel/50 p-3">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-dim">{tr('Les 6 étapes, expliquées simplement')}</h3>
          <ol className="mt-2 grid grid-cols-1 lg:grid-cols-2 gap-1.5">
            {nodes.map((node, idx) => {
              const ui = STATUS_UI[node.status];
              return (
                <li key={node.id} className="flex items-start gap-2 rounded-md border border-line/70 bg-card/40 px-2 py-1.5">
                  <span className="mt-0.5 inline-flex w-4 h-4 shrink-0 items-center justify-center rounded-full border border-line bg-panel text-[9px] font-mono text-mut">
                    {idx + 1}
                  </span>
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="text-[11px] font-semibold text-txt">{node.title}</span>
                      <span className={cn('text-[9px] font-mono', ui.text)}>{tr(ui.label)}</span>
                    </div>
                    <div className="text-[10.5px] text-mut leading-snug">{node.simple}</div>
                    <div className="text-[10.5px] text-txt/80 leading-snug">{node.plain}</div>
                  </div>
                </li>
              );
            })}
          </ol>
        </div>

        <div className="rounded-lg border border-line bg-panel/50 p-3">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-dim">
            {tr('Raisons de rejet courantes — traduites en mots simples')}
          </h3>
          <div className="mt-2 grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-1.5">
            {REJECTION_GLOSSARY.map((item) => (
              <div key={item.code} className="rounded-md border border-line/70 bg-card/40 px-2 py-1.5">
                <div className="font-mono text-[9.5px] text-acc/90">{item.code}</div>
                <div className="mt-0.5 text-[10.5px] text-txt/85 leading-snug">{tr(item.plain)}</div>
              </div>
            ))}
          </div>
        </div>
      </CollapsibleSection>

      {/* 5. Trades exécutés & événements RiskGuard (replié par défaut) */}
      <CollapsibleSection
        id="exec-events"
        headingLevel={2}
        icon={Search}
        title={tr('Trades exécutés & événements RiskGuard')}
        defaultOpen={false}
        badge={<span className="text-[10px] font-mono text-mut">{eventRows.length}</span>}
        actions={
          <>
            <select
              value={eventType}
              onChange={(e) => setEventType(e.target.value as 'ALL' | 'TRADE' | 'RISK' | 'ERROR')}
              className="select-dark h-6 text-[10.5px] font-mono"
              title={tr("Type d'événement")}
            >
              <option value="ALL">TRADE + RISK + ERROR</option>
              <option value="TRADE">TRADE</option>
              <option value="RISK">RISK</option>
              <option value="ERROR">ERROR</option>
            </select>
            <input
              value={eventSymbol}
              onChange={(e) => setEventSymbol(e.target.value)}
              placeholder={tr('Symbole (ex. BTCUSDc)')}
              className="h-6 w-[140px] rounded-md border border-line bg-panel px-2 text-[10.5px] font-mono text-txt placeholder:text-dim focus:outline-none focus:border-acc/50"
            />
            <input
              value={eventSearch}
              onChange={(e) => setEventSearch(e.target.value)}
              placeholder={tr('Recherche…')}
              className="h-6 w-[130px] rounded-md border border-line bg-panel px-2 text-[10.5px] font-mono text-txt placeholder:text-dim focus:outline-none focus:border-acc/50"
            />
          </>
        }
      >
        <div className="overflow-x-auto max-h-[360px] overflow-y-auto scrollbar-thin">
          <table className="w-full text-[11px]">
            <thead className="sticky top-0 bg-card z-10">
              <tr className="text-[9.5px] uppercase tracking-wider text-dim border-b border-line">
                <th className="text-left font-medium px-3 py-1.5">{tr('Heure UTC')}</th>
                <th className="text-left font-medium px-2 py-1.5">{tr('Niveau')}</th>
                <th className="text-left font-medium px-2 py-1.5">{tr('Source')}</th>
                <th className="text-left font-medium px-2 py-1.5">{tr('Message')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/60 font-mono">
              {eventRows.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-3 py-4 text-center text-dim font-sans">
                    {tr('Aucun événement TRADE/RISK/ERROR dans les logs chargés. Le journal structuré des décisions (exécuté / rejeté / bloqué / échoué, avec ticket et prix) est disponible dans le Scanner ci-dessus.')}
                  </td>
                </tr>
              )}
              {eventRows.map((l, i) => {
                const style = LEVEL_STYLES[l.level] ?? LEVEL_STYLES.INFO;
                return (
                  <tr key={`${l.timestamp}-${i}`} className="hover:bg-white/[0.02] align-top">
                    <td className="px-3 py-1.5 text-mut whitespace-nowrap">{formatUtcDateTime(l.timestamp).replace(' UTC', '')}</td>
                    <td className="px-2 py-1.5">
                      <span className={cn('text-[9.5px] font-bold px-1.5 py-0.5 rounded', style.bg, style.text)}>{l.level}</span>
                    </td>
                    <td className="px-2 py-1.5 text-mut whitespace-nowrap">{l.source}</td>
                    <td className="px-2 py-1.5 text-txt whitespace-pre-wrap break-words">
                      {l.message}
                      {l.metadata && Object.keys(l.metadata).length > 0 && (
                        <span className="block text-[9.5px] text-dim mt-0.5 break-all">{JSON.stringify(l.metadata)}</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </CollapsibleSection>
    </div>
  );
}
