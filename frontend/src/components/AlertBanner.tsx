import { ShieldAlert, WifiOff, PauseCircle, ArrowRight, AlertTriangle } from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { formatUtcTime } from '@/lib/format';
import { tr } from '@/lib/i18n';

export function AlertBanner() {
  const health = useTelemetryStore((s) => s.health);
  const logs = useTelemetryStore((s) => s.logs);
  const wsConnected = useTelemetryStore((s) => s.wsConnected);
  const wsConnecting = useTelemetryStore((s) => s.wsConnecting);
  const wsError = useTelemetryStore((s) => s.wsError);
  const setActiveView = useTelemetryStore((s) => s.setActiveView);

  const wsDown = !wsConnected && !wsConnecting;
  const telemetryInterrupted = wsDown || Boolean(wsError);

  const killCause = logs.find(
    (l) =>
      (l.level === 'RISK' || l.level === 'ERROR' || l.level === 'WARN') &&
      /kill[- ]switch/i.test(l.message) &&
      !/health: kill_switch active/i.test(l.message) &&
      !/r[eé]initialis|reinitialized|kill switch cleared|kill_switch cleared|deactiv/i.test(l.message)
  );
  const killActive = health?.bot_state === 'KILL_SWITCH_ACTIVE';

  if (killActive) {
    return (
      <div className="shrink-0 min-h-[34px] flex items-center justify-between gap-2 px-2 sm:px-3 py-1.5 border-b border-bad/35 bg-bad/10 stripes-danger animate-banner-in" role="alert">
        <div className="flex items-center gap-2 min-w-0">
          <ShieldAlert className="w-4 h-4 text-bad shrink-0" />
          <span className="text-xs font-semibold text-bad whitespace-nowrap">{tr('KILL SWITCH ACTIF')}</span>
          {telemetryInterrupted && (
            <span
              className="inline-flex items-center gap-1 chip border-warn/40 bg-warn/10 text-warn whitespace-nowrap"
              title={wsError || tr('WebSocket déconnecté : données possiblement figées')}
            >
              <WifiOff className="w-3 h-3" /> {tr('télémétrie coupée')}
            </span>
          )}
          <span className="text-[11px] text-txt/80 truncate">
            <span className="hidden md:inline">{tr('Nouvelles entrées bloquées · positions ouvertes non modifiées · ')}</span>
            {killCause ? (
              <>
                {tr('Cause :')} <span className="font-mono text-bad/90">{killCause.message}</span>
                <span className="text-dim font-mono hidden sm:inline"> ({formatUtcTime(killCause.timestamp)} UTC)</span>
              </>
            ) : (
              <span className="hidden md:inline">{tr('Déclenchement manuel ou RiskGuard (cause non journalisée dans le flux courant)')}</span>
            )}
          </span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <button type="button" onClick={() => setActiveView('risk')} className="btn-ghost border-bad/30 text-bad hover:text-bad hover:bg-bad/15 h-6 px-2">
            {tr('Risk')} <ArrowRight className="w-3 h-3" />
          </button>
          <button type="button" onClick={() => setActiveView('logs')} className="btn-ghost border-bad/30 text-bad hover:text-bad hover:bg-bad/15 h-6 px-2">
            {tr('Logs')}
          </button>
        </div>
      </div>
    );
  }

  const mt5Down = health?.execution_mode === 'LIVE_MT5' && !health.mt5_connected;
  const degraded = health?.bot_state === 'DEGRADED' || mt5Down;
  const paused = health?.bot_state === 'PAUSED';

  if (degraded) {
    return (
      <div className="shrink-0 min-h-[32px] flex items-center gap-2 px-3 py-1.5 border-b border-bad/30 bg-bad/10 animate-banner-in">
        <AlertTriangle className="w-4 h-4 text-bad shrink-0" />
        <span className="text-xs font-semibold text-bad">{tr('MODE DÉGRADÉ')}</span>
        <span className="text-[11px] text-txt/80 truncate">
          {mt5Down ? tr('MT5 déconnecté — exécution impossible') : tr('Connexion broker ou état bot dégradé')}
        </span>
      </div>
    );
  }

  if (paused) {
    return (
      <div className="shrink-0 min-h-[32px] flex items-center gap-2 px-3 py-1.5 border-b border-warn/30 bg-warn/10 animate-banner-in">
        <PauseCircle className="w-4 h-4 text-warn shrink-0" />
        <span className="text-xs font-semibold text-warn">{tr('BOT EN PAUSE')}</span>
        <span className="text-[11px] text-txt/80 truncate">{tr("Aucune nouvelle entrée tant que le bot n'est pas relancé.")}</span>
      </div>
    );
  }

  if (wsDown || wsError) {
    return (
      <div className="shrink-0 min-h-[32px] flex items-center gap-2 px-3 py-1.5 border-b border-warn/30 bg-warn/10 animate-banner-in">
        <WifiOff className="w-4 h-4 text-warn shrink-0" />
        <span className="text-xs font-semibold text-warn">{tr('TÉLÉMÉTRIE INTERROMPUE')}</span>
        <span className="text-[11px] text-txt/80 truncate">{wsError || tr('WebSocket déconnecté — reconnexion automatique en cours…')}</span>
      </div>
    );
  }

  return null;
}
