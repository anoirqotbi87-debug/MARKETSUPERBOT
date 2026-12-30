import { useEffect } from 'react';
import { Sidebar } from '@/components/Sidebar';
import { CommandBar } from '@/components/CommandBar';
import { AlertBanner } from '@/components/AlertBanner';
import { CockpitView } from '@/views/CockpitView';
import { PositionsView } from '@/views/PositionsView';
import { ExecutionView } from '@/views/ExecutionView';
import { RiskView } from '@/views/RiskView';
import { LogsView } from '@/views/LogsView';
import { useTelemetryWebSocket } from '@/hooks/useTelemetryWebSocket';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { useLang } from '@/lib/i18n';
import type { ViewId } from '@/types/telemetry';

const VIEW_ORDER: ViewId[] = ['cockpit', 'positions', 'execution', 'risk', 'logs'];

export function App() {
  // Abonnement a la langue : tout changement re-rend l'arbre complet avec les textes traduits.
  useLang();
  useTelemetryWebSocket();
  const activeView = useTelemetryStore((s) => s.activeView);
  const setActiveView = useTelemetryStore((s) => s.setActiveView);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!e.altKey || e.ctrlKey || e.metaKey) return;
      const idx = ['1', '2', '3', '4', '5'].indexOf(e.key);
      if (idx >= 0) {
        e.preventDefault();
        setActiveView(VIEW_ORDER[idx]);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [setActiveView]);

  return (
    <div className="h-screen w-screen overflow-hidden flex bg-bg text-txt">
      <Sidebar />
      <div className="flex-1 min-w-0 min-h-0 flex flex-col overflow-hidden">
        <CommandBar />
        <AlertBanner />
        <main className="flex-1 min-h-0 overflow-hidden relative">
          <div key={activeView} className="h-full min-h-0 animate-view-in">
            {activeView === 'cockpit' && <CockpitView />}
            {activeView === 'positions' && <PositionsView />}
            {activeView === 'execution' && <ExecutionView />}
            {activeView === 'risk' && <RiskView />}
            {activeView === 'logs' && <LogsView />}
          </div>
        </main>
      </div>
    </div>
  );
}
