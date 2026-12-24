import { useEffect, useState } from 'react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { useTelemetryWebSocket } from '@/hooks/useTelemetryWebSocket';
import { CommandBar } from '@/components/CommandBar';
import { KPIBar } from '@/components/KPIBar';
import { ChartPanel } from '@/components/ChartPanel';
import { PositionsPanel } from '@/components/PositionsPanel';
import { ConfigPanel } from '@/components/ConfigPanel';
import { LogsPanel } from '@/components/LogsPanel';
import { LayoutDashboard, BarChart3, ListChecks, Settings, Terminal, HelpCircle, X } from 'lucide-react';
import { api, clearApiAccessToken } from '@/services/api';

const TABS = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'chart', label: 'Chart', icon: BarChart3 },
  { id: 'positions', label: 'Positions', icon: ListChecks },
  { id: 'config', label: 'Config & Agents', icon: Settings },
  { id: 'logs', label: 'Logs', icon: Terminal },
] as const;

type TabId = typeof TABS[number]['id'];

export function App() {
  const wsConnected = useTelemetryStore((s) => s.wsConnected);
  const wsError = useTelemetryStore((s) => s.wsError);
  const wsConnecting = useTelemetryStore((s) => s.wsConnecting);
  const health = useTelemetryStore((s) => s.health);
  const [activeTab, setActiveTab] = useState<TabId>('dashboard');
  const [showHelp, setShowHelp] = useState(false);
  const [showKillConfirm, setShowKillConfirm] = useState(false);

  useTelemetryWebSocket();

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // Ignore shortcuts when typing in inputs
      const target = e.target as HTMLElement;
      if (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable) {
        return;
      }

      // Alt + number for tab switching
      if (e.altKey && e.key >= '1' && e.key <= '5') {
        e.preventDefault();
        const index = parseInt(e.key) - 1;
        if (TABS[index]) {
          setActiveTab(TABS[index].id);
        }
        return;
      }

      // Global shortcuts (without modifiers)
      switch (e.key) {
        case '?':
          e.preventDefault();
          setShowHelp(!showHelp);
          break;
        case ' ': // Space - Pause/Resume
          e.preventDefault();
          if (health?.bot_state === 'RUNNING') {
            api.controlPause();
          } else if (health?.bot_state === 'PAUSED') {
            api.controlStart();
          }
          break;
        case '1': // Timeframe M1
          if (activeTab === 'chart' || activeTab === 'dashboard') {
            e.preventDefault();
            useTelemetryStore.getState().setSelectedTimeframe('M1');
          }
          break;
        case '2': // Timeframe M5
          if (activeTab === 'chart' || activeTab === 'dashboard') {
            e.preventDefault();
            useTelemetryStore.getState().setSelectedTimeframe('M5');
          }
          break;
        case '3': // Timeframe M15
          if (activeTab === 'chart' || activeTab === 'dashboard') {
            e.preventDefault();
            useTelemetryStore.getState().setSelectedTimeframe('M15');
          }
          break;
        case '4': // Timeframe H1
          if (activeTab === 'chart' || activeTab === 'dashboard') {
            e.preventDefault();
            useTelemetryStore.getState().setSelectedTimeframe('H1');
          }
          break;
        case 'r': // Recenter/auto-scale chart
        case 'R':
          if (activeTab === 'chart' || activeTab === 'dashboard') {
            e.preventDefault();
            // Trigger chart auto-scale (handled by lightweight-charts double-click)
            console.log('Recenter chart - double-click on price scale');
          }
          break;
        case 'g': // Toggle chart/equity
        case 'G':
          if (activeTab === 'chart' || activeTab === 'dashboard') {
            e.preventDefault();
            const currentType = useTelemetryStore.getState().chartType;
            useTelemetryStore.getState().setChartType(currentType === 'candles' ? 'equity' : 'candles');
          }
          break;
        case 'k': // Kill switch with Alt
          if (e.altKey) {
            e.preventDefault();
            setShowKillConfirm(true);
          }
          break;
        case 'Escape':
          setShowHelp(false);
          setShowKillConfirm(false);
          break;
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activeTab, health?.bot_state, showHelp]);

  const handleKillSwitch = async (activate: boolean) => {
    await api.controlKillSwitch(activate);
    setShowKillConfirm(false);
  };

  const renderTabContent = () => {
    switch (activeTab) {
      case 'dashboard':
        return (
          <div className="flex flex-col h-full min-h-0 overflow-y-auto">
            <KPIBar />
            <div className="flex-1 flex overflow-hidden min-h-[280px]">
              <ChartPanel />
              <div className="w-96 border-l border-line flex-shrink-0 hidden lg:block">
                <PositionsPanel />
              </div>
            </div>
          </div>
        );
      case 'chart':
        return <ChartPanel />;
      case 'positions':
        return <PositionsPanel />;
      case 'config':
        return <ConfigPanel />;
      case 'logs':
        return <LogsPanel />;
    }
  };

  return (
    <div className="h-screen w-screen flex flex-col bg-bg">
      <CommandBar />
      {(wsConnecting || wsError) && (
        <div className={`px-3 py-2 text-xs flex items-center gap-3 ${wsError ? 'bg-bad/20 text-bad' : 'bg-acc/10 text-acc'}`} role="status">
          {wsError ? `Session API bloquée : ${wsError}` : 'Connexion sécurisée en cours…'}
          {wsError && (
            <button
              type="button"
              className="ml-auto underline"
              onClick={() => {
                clearApiAccessToken();
                window.location.reload();
              }}
            >
              Effacer la session
            </button>
          )}
        </div>
      )}

      <div className="flex-1 flex overflow-hidden">
        <nav className="w-16 border-r border-line bg-card/50 flex flex-col items-center py-4 gap-1 flex-shrink-0">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`p-2 rounded-lg transition-colors ${
                activeTab === tab.id
                  ? 'bg-acc/20 text-acc'
                  : 'text-mut hover:text-txt hover:bg-line'
              }`}
              title={`${tab.label} (Alt+${TABS.indexOf(tab) + 1})`}
            >
              <tab.icon className="w-5 h-5" />
            </button>
          ))}
        </nav>

        <main className="flex-1 overflow-hidden relative">
          {renderTabContent()}
        </main>
      </div>

      <div className={`h-2 fixed bottom-0 left-0 right-0 transition-colors ${wsConnected ? 'bg-ok' : 'bg-bad'}`} />

      {/* Help Modal */}
      {showHelp && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70" onClick={() => setShowHelp(false)}>
          <div className="bg-card border border-line rounded-xl p-6 w-full max-w-md mx-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-semibold">Keyboard Shortcuts</h2>
              <button onClick={() => setShowHelp(false)} className="p-1 text-mut hover:text-txt"><X className="w-5 h-5" /></button>
            </div>
            <div className="space-y-3 text-sm">
              <div className="grid grid-cols-2 gap-2 text-mut">
                <span className="font-mono px-2 py-1 bg-bg rounded">Space</span>
                <span>Pause / Resume</span>
                <span className="font-mono px-2 py-1 bg-bg rounded">1/2/3/4</span>
                <span>M1 / M5 / M15 / H1</span>
                <span className="font-mono px-2 py-1 bg-bg rounded">R</span>
                <span>Recenter Chart</span>
                <span className="font-mono px-2 py-1 bg-bg rounded">G</span>
                <span>Toggle Chart/Equity</span>
                <span className="font-mono px-2 py-1 bg-bg rounded">Alt+K</span>
                <span>Kill Switch</span>
                <span className="font-mono px-2 py-1 bg-bg rounded">Alt+1-5</span>
                <span>Switch Tabs</span>
                <span className="font-mono px-2 py-1 bg-bg rounded">?</span>
                <span>This Help</span>
                <span className="font-mono px-2 py-1 bg-bg rounded">Esc</span>
                <span>Close Modals</span>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Kill Switch Confirm Modal */}
      {showKillConfirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70" onClick={() => setShowKillConfirm(false)}>
          <div className="bg-card border border-bad/50 rounded-xl p-6 w-full max-w-md mx-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-2 text-bad mb-4">
              <HelpCircle className="w-5 h-5" />
              <h2 className="text-lg font-semibold">Confirm Kill Switch</h2>
            </div>
            <p className="text-mut mb-6">This will immediately stop all trading activity and flatten positions if configured. Are you sure?</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowKillConfirm(false)} className="px-4 py-2 rounded-lg bg-line text-txt hover:bg-mut transition-colors">Cancel</button>
              <button onClick={() => handleKillSwitch(true)} className="px-4 py-2 rounded-lg bg-bad text-white hover:bg-bad/90 transition-colors">Activate Kill Switch</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}