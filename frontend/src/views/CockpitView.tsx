import { KPIBand } from '@/components/KPIBand';
import { ChartPanel } from '@/components/ChartPanel';
import { PositionsPanel } from '@/components/PositionsPanel';
import { SignalCard } from '@/components/SignalCard';
import { ActivityFeed } from '@/components/ActivityFeed';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { cn } from '@/lib/format';
import { tr } from '@/lib/i18n';

export function CockpitView() {
  const rightPanelOpen = useTelemetryStore((s) => s.rightPanelOpen);

  return (
    // Desktop (>= md) : tout tient dans 100vh sans scroll. Mobile/tablette portrait : empilé, scroll vertical naturel.
    <div className="h-full min-h-0 flex flex-col overflow-y-auto md:overflow-hidden scrollbar-thin">
      <KPIBand />
      <div className="md:flex-1 md:min-h-0 flex flex-col md:flex-row md:overflow-hidden">
        <div className="h-[340px] sm:h-[420px] md:h-auto md:flex-1 min-h-0 min-w-0 flex flex-col">
          <ChartPanel />
        </div>
        {rightPanelOpen && (
          <aside
            className={cn(
              'shrink-0 flex flex-col gap-2 p-2 border-t md:border-t-0 md:border-l border-line bg-panel/40 md:h-full md:overflow-y-auto scrollbar-thin',
              'md:w-[300px] lg:w-[320px] xl:w-[344px]'
            )}
            aria-label={tr('Panneau positions, signaux et activité')}
          >
            <PositionsPanel />
            <SignalCard />
            <ActivityFeed />
          </aside>
        )}
      </div>
    </div>
  );
}
