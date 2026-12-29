import { useMemo, useState } from 'react';
import {
  Activity,
  Brain,
  CheckCircle2,
  Filter,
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
import type { BotConfigPayload, LogEntry, SignalType } from '@/types/telemetry';
import { LEVEL_STYLES, cn, formatLag, formatUtcDateTime, formatUtcTime } from '@/lib/format';

type NodeStatus = 'ok' | 'warn' | 'bad' | 'idle';

interface PipelineNode {
  id: string;
  title: string;
  subtitle: string;
  status: NodeStatus;
  metric: string;
  reason: string;
  icon: LucideIcon;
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

interface SignalRow {
  symbol: string;
  time: number;
  signal: SignalType;
  confidence: number;
  regime: string;
  valid: boolean;
  statusLabel: 'Validé' | 'Sous seuil' | 'Neutre';
}

export function ExecutionView() {
  const health = useTelemetryStore((s) => s.health);
  const config = useTelemetryStore((s) => s.config);
  const account = useTelemetryStore((s) => s.account);
  const positions = useTelemetryStore((s) => s.positions);
  const ticks = useTelemetryStore((s) => s.ticks);
  const signalsMap = useTelemetryStore((s) => s.signals);
  const logs = useTelemetryStore((s) => s.logs);
  const pendingLevels = useTelemetryStore((s) => s.pendingLevels);

  const [signalSymbol, setSignalSymbol] = useState('ALL');
  const [signalStatus, setSignalStatus] = useState<'ALL' | 'VALID' | 'BELOW' | 'NONE'>('ALL');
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

  const signalRows = useMemo<SignalRow[]>(() => {
    const rows: SignalRow[] = [];
    signalsMap.forEach((arr, symbol) => {
      (arr || []).forEach((s) => {
        const valid = s.signal !== 'NONE' && threshold !== null && s.confidence >= threshold;
        rows.push({
          symbol,
          time: s.time,
          signal: s.signal,
          confidence: s.confidence,
          regime: s.regime || '—',
          valid,
          statusLabel: s.signal === 'NONE' ? 'Neutre' : valid ? 'Validé' : 'Sous seuil',
        });
      });
    });
    return rows.sort((a, b) => b.time - a.time);
  }, [signalsMap, threshold]);

  const filteredSignals = useMemo(() => {
    return signalRows.filter((r) => {
      if (signalSymbol !== 'ALL' && r.symbol !== signalSymbol) return false;
      if (signalStatus === 'VALID' && !r.valid) return false;
      if (signalStatus === 'BELOW' && !(r.signal !== 'NONE' && !r.valid)) return false;
      if (signalStatus === 'NONE' && r.signal !== 'NONE') return false;
      return true;
    });
  }, [signalRows, signalSymbol, signalStatus]);

  const signalSymbols = useMemo(() => {
    const set = new Set<string>();
    signalRows.forEach((r) => set.add(r.symbol));
    (config?.symbols ?? []).forEach((s) => set.add(s));
    return Array.from(set).sort();
  }, [signalRows, config?.symbols]);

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

    const tickStatus: NodeStatus = !health ? 'idle' : !health.mt5_connected ? 'bad' : health.tick_lag_ms > 5000 ? 'warn' : 'ok';
    const tickReason = !health
      ? 'Télémétrie non initialisée'
      : !health.mt5_connected
        ? 'MT5 déconnecté — aucun tick reçu'
        : health.tick_lag_ms > 5000
          ? `Dernier tick vieux de ${formatLag(health.tick_lag_ms)} (marché possiblement fermé ou flux figé)`
          : 'Flux de ticks actif';

    const exceeded = spreadRows.filter((r) => r.exceeded);
    const lagExceeded = Boolean(health && health.tick_lag_ms > 5000);
    const filterStatus: NodeStatus = !health ? 'idle' : exceeded.length > 0 ? 'warn' : lagExceeded ? 'warn' : 'ok';
    const filterReason =
      exceeded.length > 0
        ? `Spread au-dessus de la limite : ${exceeded.map((r) => `${r.symbol} ${r.spread}/${r.limit} pts`).join(', ')}`
        : lastSpreadLog
          ? `${formatUtcTime(lastSpreadLog.timestamp)} UTC · ${lastSpreadLog.message}`
          : lagExceeded
            ? `Lag ${formatLag(health?.tick_lag_ms)} > 5 s (seuil de filtre lag non exposé par le backend)`
            : 'Spreads sous les limites configurées';

    const actionable = signalRows.filter((r) => r.signal !== 'NONE');
    const validCount = actionable.filter((r) => r.valid).length;
    const latestActionable = actionable[0] ?? null;
    const engineMode = config?.signal_engine_mode ?? '—';
    const engineOff = !config || engineMode === 'OFF';
    const signalStatus: NodeStatus = engineOff ? 'warn' : 'ok';
    const signalReason = engineOff
      ? `Moteur de signaux ${engineMode} — aucun signal exploitable`
      : latestActionable
        ? `Dernier ${latestActionable.signal} ${latestActionable.symbol} ${(latestActionable.confidence * 100).toFixed(1)}% (seuil ${threshold !== null ? `${(threshold * 100).toFixed(0)}%` : '—'}) · ${latestActionable.valid ? 'validé' : 'sous seuil'}`
        : lastSignalLog
          ? `${formatUtcTime(lastSignalLog.timestamp)} UTC · ${lastSignalLog.message}`
          : 'Aucun signal BUY/SELL dans le flux courant';

    const riskStatus: NodeStatus = killActive ? 'bad' : health?.bot_state === 'PAUSED' ? 'warn' : riskGuardActive ? 'ok' : 'idle';
    const riskReason = killActive
      ? lastRiskLog
        ? `${formatUtcTime(lastRiskLog.timestamp)} UTC · ${lastRiskLog.message}`
        : 'Kill-switch actif'
      : health?.bot_state === 'PAUSED'
        ? 'Bot en pause — RiskGuard veille'
        : riskGuardActive
          ? `Agents actifs : ${health?.active_agents.join(', ')}`
          : 'RiskGuard non détecté dans les agents actifs';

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
      ? 'Télémétrie non initialisée'
      : !health.mt5_connected
        ? 'MT5 déconnecté — ordres impossibles'
        : killActive
          ? 'Nouvelles entrées bloquées par le kill-switch (positions existantes conservées)'
          : !live
            ? `Mode ${health.execution_mode} — pas d'ordre réel`
            : health.bot_state === 'PAUSED'
              ? 'Bot en pause — entrées suspendues'
              : !health.algo_trading_enabled
                ? 'Algo trading désactivé côté terminal MT5/licence'
                : lastTradeLog
                  ? `${formatUtcTime(lastTradeLog.timestamp)} UTC · ${lastTradeLog.message}`
                  : 'Aucun événement TRADE dans le flux de logs courant';

    const unprotected = positions.filter((p) => !(p.sl > 0) || !(p.tp > 0));
    const pendingCount = Object.keys(pendingLevels).length;
    const levelsStatus: NodeStatus = positions.length === 0 ? 'idle' : pendingCount > 0 ? 'warn' : unprotected.length > 0 ? 'warn' : 'ok';
    const levelsReason =
      positions.length === 0
        ? 'Aucune position ouverte à protéger'
        : pendingCount > 0
          ? `${pendingCount} modification(s) SL/TP en cours`
          : unprotected.length > 0
            ? `${unprotected.length} position(s) sans SL et/ou TP : ${unprotected.map((p) => `#${p.ticket} ${p.symbol}`).join(', ')}`
            : 'Toutes les positions ont SL et TP définis';

    return [
      {
        id: 'tick',
        title: 'Tick reçu',
        subtitle: 'Flux MT5',
        status: tickStatus,
        metric: health ? `lag ${formatLag(health.tick_lag_ms)} · ping ${health.ping_ms} ms` : '—',
        reason: tickReason,
        icon: Radio,
      },
      {
        id: 'filter',
        title: 'Filtre Spread / Lag',
        subtitle: 'Contrôles pré-signal',
        status: filterStatus,
        metric: config ? `limite ${config.max_spread_points} pts` : 'limite —',
        reason: filterReason,
        icon: Filter,
      },
      {
        id: 'signal',
        title: 'Signaux ML / Rules',
        subtitle: `Moteur ${engineMode}`,
        status: signalStatus,
        metric: `${validCount} validé(s) / ${actionable.length} actionnable(s)`,
        reason: signalReason,
        icon: Brain,
      },
      {
        id: 'risk',
        title: 'RiskGuard',
        subtitle: `Cycle ~15 s · ${riskGuardActive ? 'agent actif' : 'agent absent'}`,
        status: riskStatus,
        metric: account ? `DD max ${account.max_drawdown_pct.toFixed(2)}% · Daily ${account.daily_drawdown_pct.toFixed(2)}%` : '—',
        reason: riskReason,
        icon: killActive ? ShieldAlert : ShieldCheck,
      },
      {
        id: 'order',
        title: 'Ordre MT5',
        subtitle: health?.execution_mode ?? '—',
        status: orderStatus,
        metric: health ? `ping ${health.ping_ms} ms · ${positions.length} position(s)` : '—',
        reason: orderReason,
        icon: TrendingUp,
      },
      {
        id: 'levels',
        title: 'SL / TP / trailing',
        subtitle: 'Protection des positions',
        status: levelsStatus,
        metric: positions.length > 0 ? `${positions.length - unprotected.length}/${positions.length} protégée(s)` : '0 position',
        reason: levelsReason,
        icon: Activity,
      },
    ];
  }, [health, config, account, positions, spreadRows, signalRows, threshold, logs, pendingLevels, killActive, live]);

  const lastError = logs.find((l) => l.level === 'ERROR');

  return (
    <div className="h-full overflow-y-auto scrollbar-thin p-3 space-y-3">
      <div className="panel">
        <header className="panel-header">
          <div className="flex items-center gap-2">
            <Activity className="w-4 h-4 text-acc" />
            <h1 className="text-xs font-semibold uppercase tracking-wider">Chaîne d'exécution — pipeline de décision</h1>
          </div>
          <span className="text-[10px] font-mono text-dim">Statuts dérivés de /api/state, /api/config, ticks WS et logs streamés</span>
        </header>
        <div className="p-3">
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
                  <div className="mt-1.5 inline-flex items-center gap-1 text-[9px] font-mono">
                    {node.status === 'ok' ? (
                      <CheckCircle2 className={cn('w-3 h-3', ui.text)} />
                    ) : node.status === 'idle' ? (
                      <span className="w-3 h-3 rounded-full border border-dim inline-block" />
                    ) : (
                      <XCircle className={cn('w-3 h-3', ui.text)} />
                    )}
                    <span className={ui.text}>{ui.label}</span>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="mt-3 grid grid-cols-1 lg:grid-cols-2 gap-3">
            <div className="rounded-lg border border-line bg-panel/50 p-2.5">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-dim mb-1.5">Spreads courants vs limites</div>
              <div className="flex flex-wrap gap-1.5">
                {spreadRows.length === 0 && <span className="text-[10.5px] text-dim">Aucun tick spread reçu.</span>}
                {spreadRows.map((r) => (
                  <span
                    key={r.symbol}
                    className={cn(
                      'inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[10px] font-mono',
                      r.exceeded ? 'border-bad/40 bg-bad/10 text-bad' : r.spread === null ? 'border-line text-dim' : 'border-line bg-card/60 text-mut'
                    )}
                    title={`${r.symbol} : spread ${r.spread ?? '—'} pts${r.limit !== null ? ` / limite ${r.limit} pts` : ''}`}
                  >
                    <span className="text-txt">{r.symbol}</span>
                    <span className="tabular-nums">{r.spread !== null ? `${r.spread} pts` : '—'}</span>
                    {r.limit !== null && <span className="text-dim">/ {r.limit}</span>}
                  </span>
                ))}
              </div>
            </div>
            <div className="rounded-lg border border-line bg-panel/50 p-2.5">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-dim mb-1.5">Dernière erreur / rejet journalisé</div>
              {lastError ? (
                <div className="text-[10.5px] font-mono text-bad/90 break-words">
                  <span className="text-dim">{formatUtcDateTime(lastError.timestamp)}</span> · {lastError.source} — {lastError.message}
                </div>
              ) : (
                <div className="text-[10.5px] text-dim">Aucune ligne ERROR dans les logs chargés.</div>
              )}
            </div>
          </div>

          <div className="mt-3 rounded-lg border border-warn/25 bg-warn/[0.05] px-2.5 py-1.5 text-[10.5px] text-mut leading-relaxed">
            <span className="text-warn font-medium">Limitation backend :</span> les événements structurés d'ordre (envoi, fill, rejet, trailing) ne sont pas exposés
            par l'API/WS. Les nœuds ci-dessus n'affichent que des données réelles disponibles (santé, ticks, spreads, signaux, positions, logs) ; aucune latence
            d'exécution n'est inventée. Le tableau ci-dessous reprend les lignes TRADE/RISK/ERROR issues du flux de logs.
          </div>
        </div>
      </div>

      <div className="panel">
        <header className="panel-header">
          <div className="flex items-center gap-2">
            <ListFilter className="w-4 h-4 text-acc" />
            <h2 className="text-xs font-semibold uppercase tracking-wider">Signaux (ML / Rules)</h2>
            <span className="text-[10px] font-mono text-mut">{filteredSignals.length} / {signalRows.length}</span>
          </div>
          <div className="flex items-center gap-1.5">
            <select value={signalSymbol} onChange={(e) => setSignalSymbol(e.target.value)} className="select-dark h-6 text-[10.5px] font-mono" title="Filtrer par symbole">
              <option value="ALL">Tous symboles</option>
              {signalSymbols.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <select
              value={signalStatus}
              onChange={(e) => setSignalStatus(e.target.value as 'ALL' | 'VALID' | 'BELOW' | 'NONE')}
              className="select-dark h-6 text-[10.5px] font-mono"
              title="Filtrer par statut vs seuil"
            >
              <option value="ALL">Tous statuts</option>
              <option value="VALID">Validé (≥ seuil)</option>
              <option value="BELOW">Sous seuil</option>
              <option value="NONE">Neutre</option>
            </select>
          </div>
        </header>
        <div className="overflow-x-auto">
          <table className="w-full text-[11px]">
            <thead>
              <tr className="text-[9.5px] uppercase tracking-wider text-dim border-b border-line">
                <th className="text-left font-medium px-3 py-1.5">Heure UTC</th>
                <th className="text-left font-medium px-2 py-1.5">Symbole</th>
                <th className="text-left font-medium px-2 py-1.5">Signal</th>
                <th className="text-right font-medium px-2 py-1.5">Confiance</th>
                <th className="text-right font-medium px-2 py-1.5">Seuil</th>
                <th className="text-left font-medium px-2 py-1.5">Régime</th>
                <th className="text-left font-medium px-2 py-1.5">Statut</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/60 font-mono">
              {filteredSignals.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-3 py-4 text-center text-dim font-sans">
                    Aucun signal à afficher (le flux peut contenir uniquement des signaux neutres ou aucun signal).
                  </td>
                </tr>
              )}
              {filteredSignals.slice(0, 120).map((r, i) => (
                <tr key={`${r.symbol}-${r.time}-${i}`} className="hover:bg-white/[0.02]">
                  <td className="px-3 py-1.5 text-mut whitespace-nowrap">{formatUtcDateTime(r.time * 1000).replace(' UTC', '')}</td>
                  <td className="px-2 py-1.5 text-txt">{r.symbol}</td>
                  <td className="px-2 py-1.5">
                    <span
                      className={cn(
                        'text-[9.5px] font-bold px-1.5 py-0.5 rounded',
                        r.signal === 'BUY' ? 'bg-ok/15 text-ok' : r.signal === 'SELL' ? 'bg-bad/15 text-bad' : 'bg-white/[0.05] text-dim'
                      )}
                    >
                      {r.signal}
                    </span>
                  </td>
                  <td className="px-2 py-1.5 text-right tabular-nums text-txt">{(r.confidence * 100).toFixed(1)}%</td>
                  <td className="px-2 py-1.5 text-right tabular-nums text-mut">{threshold !== null ? `${(threshold * 100).toFixed(0)}%` : '—'}</td>
                  <td className="px-2 py-1.5 text-mut">{r.regime}</td>
                  <td className={cn('px-2 py-1.5', r.statusLabel === 'Validé' ? 'text-ok' : r.statusLabel === 'Sous seuil' ? 'text-warn' : 'text-dim')}>{r.statusLabel}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel">
        <header className="panel-header">
          <div className="flex items-center gap-2">
            <Search className="w-4 h-4 text-acc" />
            <h2 className="text-xs font-semibold uppercase tracking-wider">Trades exécutés & événements RiskGuard</h2>
            <span className="text-[10px] font-mono text-mut">{eventRows.length}</span>
          </div>
          <div className="flex items-center gap-1.5 flex-wrap justify-end">
            <select value={eventType} onChange={(e) => setEventType(e.target.value as 'ALL' | 'TRADE' | 'RISK' | 'ERROR')} className="select-dark h-6 text-[10.5px] font-mono" title="Type d'événement">
              <option value="ALL">TRADE + RISK + ERROR</option>
              <option value="TRADE">TRADE</option>
              <option value="RISK">RISK</option>
              <option value="ERROR">ERROR</option>
            </select>
            <input
              value={eventSymbol}
              onChange={(e) => setEventSymbol(e.target.value)}
              placeholder="Symbole (ex. BTCUSDc)"
              className="h-6 w-[140px] rounded-md border border-line bg-panel px-2 text-[10.5px] font-mono text-txt placeholder:text-dim focus:outline-none focus:border-acc/50"
            />
            <input
              value={eventSearch}
              onChange={(e) => setEventSearch(e.target.value)}
              placeholder="Recherche…"
              className="h-6 w-[130px] rounded-md border border-line bg-panel px-2 text-[10.5px] font-mono text-txt placeholder:text-dim focus:outline-none focus:border-acc/50"
            />
          </div>
        </header>
        <div className="overflow-x-auto max-h-[360px] overflow-y-auto scrollbar-thin">
          <table className="w-full text-[11px]">
            <thead className="sticky top-0 bg-card z-10">
              <tr className="text-[9.5px] uppercase tracking-wider text-dim border-b border-line">
                <th className="text-left font-medium px-3 py-1.5">Heure UTC</th>
                <th className="text-left font-medium px-2 py-1.5">Niveau</th>
                <th className="text-left font-medium px-2 py-1.5">Source</th>
                <th className="text-left font-medium px-2 py-1.5">Message</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/60 font-mono">
              {eventRows.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-3 py-4 text-center text-dim font-sans">
                    Aucun événement TRADE/RISK/ERROR dans les logs chargés. Les lignes TRADE proviennent des messages contenant « order/position/ticket »
                    journalisés par le bot ; aucun historique structuré n'est fourni par le backend.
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
      </div>
    </div>
  );
}
