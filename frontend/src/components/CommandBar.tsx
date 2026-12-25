import { useState, useEffect } from 'react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { Wifi, Zap, AlertTriangle, Circle, Clock } from 'lucide-react';
import { format } from 'date-fns';
import { api } from '@/services/api';

export function CommandBar() {
  const wsConnected = useTelemetryStore((s) => s.wsConnected);
  const wsConnecting = useTelemetryStore((s) => s.wsConnecting);
  const wsError = useTelemetryStore((s) => s.wsError);
  const health = useTelemetryStore((s) => s.health);
  const account = useTelemetryStore((s) => s.account);
  const [killConfirm, setKillConfirm] = useState(false);
  const [utcTime, setUtcTime] = useState(() => format(new Date(), "HH:mm:ss 'UTC'"));

  useEffect(() => {
    const id = setInterval(() => setUtcTime(format(new Date(), "HH:mm:ss 'UTC'")), 1000);
    return () => clearInterval(id);
  }, []);

  const handleStart = async () => {
    await api.controlStart();
  };

  const handlePause = async () => {
    await api.controlPause();
  };

  const handleKillSwitch = async (activate: boolean) => {
    if (activate && !killConfirm) {
      setKillConfirm(true);
      setTimeout(() => setKillConfirm(false), 3000);
      return;
    }
    await api.controlKillSwitch(activate);
    setKillConfirm(false);
  };

  const getBotStateColor = (state?: string) => {
    switch (state) {
      case 'RUNNING': return 'text-ok';
      case 'PAUSED': return 'text-warn';
      case 'KILL_SWITCH_ACTIVE': return 'text-bad';
      case 'DEGRADED': return 'text-warn';
      default: return 'text-mut';
    }
  };

  const getBotStateIcon = (state?: string) => {
    switch (state) {
      case 'RUNNING': return <Zap className="w-3 h-3" />;
      case 'PAUSED': return <Circle className="w-3 h-3" />;
      case 'KILL_SWITCH_ACTIVE': return <AlertTriangle className="w-3 h-3" />;
      case 'DEGRADED': return <AlertTriangle className="w-3 h-3" />;
      default: return <Circle className="w-3 h-3" />;
    }
  };

  return (
    <header className="h-14 border-b border-line bg-card/80 backdrop-blur-sm flex items-center justify-between px-4">
      <div className="flex items-center gap-4">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-acc/20 flex items-center justify-center">
            <Zap className="w-5 h-5 text-acc" />
          </div>
          <div>
            <h1 className="font-semibold text-lg">MARKETSUPERBOT</h1>
            <div className="text-xs text-mut">Exness MT5 · Real Cent / Demo</div>
          </div>
        </div>

        <div className="hidden md:flex items-center gap-3 px-3 py-1.5 rounded-lg bg-bg border border-line">
          <Clock className="w-3 h-3 text-mut" />
          <span className="font-mono text-sm">{utcTime}</span>
        </div>

        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-bg border border-line">
          <span className={`w-2 h-2 rounded-full ${wsConnected ? 'bg-ok' : wsConnecting ? 'bg-warn animate-pulse' : 'bg-bad'}`} />
          <span className="text-xs font-mono">
            {wsConnected ? 'WS Connected' : wsConnecting ? 'Connecting...' : 'Disconnected'}
          </span>
          {wsError && <span className="text-xs text-bad">{wsError}</span>}
        </div>

        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-bg border border-line">
          <Wifi className={`w-3 h-3 ${health?.mt5_connected ? 'text-ok' : 'text-bad'}`} />
          <span className="text-xs">{health?.mt5_connected ? 'MT5 OK' : 'MT5 Offline'}</span>
          {health && (
            <>
              <span className="text-mut text-xs">|</span>
              <span className="text-xs font-mono">Ping: {health.ping_ms}ms</span>
              <span className="text-mut text-xs">|</span>
              <span className="text-xs font-mono">Tick Lag: {health.tick_lag_ms}ms</span>
            </>
          )}
        </div>

        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-bg border border-line">
          <span
            className={`px-2 py-0.5 rounded text-xs font-medium ${
              account?.account_mode === 'REAL_CENT' ? 'bg-green-900/30 text-ok border border-ok/30' :
              account?.account_mode === 'REAL_STANDARD' ? 'bg-blue-900/30 text-acc border border-acc/30' :
              'bg-yellow-900/30 text-warn border border-warn/30'
            }`}
          >
            {account?.account_mode || 'UNKNOWN'}
          </span>
          {account && (
            <span className="text-xs text-mut font-mono">
              {account.login}@{account.server}
            </span>
          )}
        </div>
      </div>

      <div className="flex items-center gap-2">
        {health && (
          <div className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-bg border border-line ${getBotStateColor(health.bot_state)}`}>
            {getBotStateIcon(health.bot_state)}
            <span className="text-sm font-medium capitalize">{health.bot_state.toLowerCase().replace('_', ' ')}</span>
            <span className="text-mut text-xs">|</span>
            <span className="text-xs capitalize">{health.execution_mode.toLowerCase().replace('_', ' ')}</span>
          </div>
        )}

        <button
          onClick={handleStart}
          disabled={health?.bot_state === 'RUNNING' || health?.bot_state === 'KILL_SWITCH_ACTIVE'}
          className="px-4 py-1.5 rounded-lg bg-ok/20 text-ok border border-ok/30 hover:bg-ok/30 disabled:opacity-50 disabled:cursor-not-allowed text-sm font-medium transition-colors"
        >
          Start
        </button>

        <button
          onClick={handlePause}
          disabled={health?.bot_state !== 'RUNNING'}
          className="px-4 py-1.5 rounded-lg bg-warn/20 text-warn border border-warn/30 hover:bg-warn/30 disabled:opacity-50 disabled:cursor-not-allowed text-sm font-medium transition-colors"
        >
          Pause
        </button>

        <button
          onClick={() => handleKillSwitch(true)}
          disabled={health?.bot_state === 'KILL_SWITCH_ACTIVE'}
          className={`px-4 py-1.5 rounded-lg border text-sm font-medium transition-colors ${
            health?.bot_state === 'KILL_SWITCH_ACTIVE'
              ? 'bg-bad/20 text-bad border-bad/30'
              : killConfirm
              ? 'bg-bad text-white border-bad animate-pulse'
              : 'bg-transparent text-bad border-bad/30 hover:bg-bad/10'
          }`}
        >
          {health?.bot_state === 'KILL_SWITCH_ACTIVE' ? 'KILL ACTIVE' : killConfirm ? 'CONFIRM?' : 'KILL SWITCH'}
        </button>

        <button
          onClick={() => handleKillSwitch(false)}
          disabled={health?.bot_state !== 'KILL_SWITCH_ACTIVE'}
          className="px-4 py-1.5 rounded-lg bg-transparent text-ok border border-ok/30 hover:bg-ok/10 disabled:opacity-50 disabled:cursor-not-allowed text-sm font-medium transition-colors"
        >
          Kill OFF
        </button>
      </div>
    </header>
  );
}