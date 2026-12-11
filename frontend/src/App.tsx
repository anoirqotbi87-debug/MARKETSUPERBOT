import { useEffect, useState } from 'react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { useTelemetryWebSocket } from '@/hooks/useTelemetryWebSocket';
import { CommandBar } from '@/components/CommandBar';
import { KPIBar } from '@/components/KPIBar';
import { ChartPanel } from '@/components/ChartPanel';
import { PositionsPanel } from '@/components/PositionsPanel';
import { ConfigPanel } from '@/components/ConfigPanel';
import { LogsPanel } from '@/components/LogsPanel';
import { LayoutDashboard, BarChart3, ListChecks, Settings, Terminal } from 'lucide-react';

const TABS = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'chart', label: 'Chart', icon: BarChart3 },
  { id: 'positions', label: 'Positions', icon: ListChecks },
  { id: 'config', label: 'Config & Agents', icon: Settings },
  { id: 'logs', label: 'Logs', icon: Terminal },
] as const;

type TabId = typeof TABS[number]['id'];

export function App() {
  const { wsConnected } = useTelemetryStore((s) => ({ wsConnected: s.wsConnected }));
  const [activeTab, setActiveTab] = useState<TabId>('dashboard');

  useTelemetryWebSocket();

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.altKey) {
        switch (e.key) {
          case '1': setActiveTab('dashboard'); break;
          case '2': setActiveTab('chart'); break;
          case '3': setActiveTab('positions'); break;
          case '4': setActiveTab('config'); break;
          case '5': setActiveTab('logs'); break;
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  const renderTabContent = () => {
    switch (activeTab) {
      case 'dashboard':
        return (
          <div className="flex flex-col h-full">
            <KPIBar />
            <div className="flex-1 flex overflow-hidden">
              <ChartPanel />
              <PositionsPanel className="w-96 border-l border-line flex-shrink-0" />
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

        <main className="flex-1 overflow-hidden">
          {renderTabContent()}
        </main>
      </div>

      <div className={`h-2 fixed bottom-0 left-0 right-0 transition-colors ${wsConnected ? 'bg-ok' : 'bg-bad'}`} />
    </div>
  );
}