import { useEffect, useState } from 'react';
import { Activity, Briefcase, ChevronLeft, ChevronRight, LayoutDashboard, ShieldAlert, Terminal, type LucideIcon } from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import type { ViewId } from '@/types/telemetry';
import { cn } from '@/lib/format';
import { setLang, tr, useLang } from '@/lib/i18n';

interface NavItem {
  id: ViewId;
  label: string;
  hint: string;
  icon: LucideIcon;
  shortcut: string;
}

const NAV_ITEMS: NavItem[] = [
  { id: 'cockpit', label: 'Cockpit Live', hint: 'Graphique, positions et KPI temps réel', icon: LayoutDashboard, shortcut: 'Alt+1' },
  { id: 'positions', label: 'Positions', hint: 'Positions ouvertes, PnL, marge et SL/TP', icon: Briefcase, shortcut: 'Alt+2' },
  { id: 'execution', label: 'Analyse & Exécution', hint: "Chaîne de décision et signaux", icon: Activity, shortcut: 'Alt+3' },
  { id: 'risk', label: 'Risk Management', hint: 'Drawdown, RiskGuard et seuils', icon: ShieldAlert, shortcut: 'Alt+4' },
  { id: 'logs', label: 'Logs & Terminal', hint: 'Console streamée et export', icon: Terminal, shortcut: 'Alt+5' },
];

const STORAGE_KEY = 'msb.sidebarExpanded';
const LANGS: Array<'fr' | 'en'> = ['fr', 'en'];

export function Sidebar() {
  const lang = useLang();
  const activeView = useTelemetryStore((s) => s.activeView);
  const setActiveView = useTelemetryStore((s) => s.setActiveView);
  const health = useTelemetryStore((s) => s.health);
  const [expanded, setExpanded] = useState<boolean>(() => {
    try {
      const stored = window.localStorage.getItem(STORAGE_KEY);
      if (stored !== null) return stored === '1';
    } catch {
      // ignore
    }
    return window.innerWidth >= 1280;
  });

  // Sous 1024px (tablette / mobile), la barre latérale reste en mode icônes (rail 52px) pour préserver la zone de contenu.
  const [narrow, setNarrow] = useState<boolean>(() => typeof window !== 'undefined' && window.matchMedia('(max-width: 1023px)').matches);
  useEffect(() => {
    const mq = window.matchMedia('(max-width: 1023px)');
    const onChange = () => setNarrow(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  const showExpanded = expanded && !narrow;

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, expanded ? '1' : '0');
    } catch {
      // ignore
    }
  }, [expanded]);

  const killActive = health?.bot_state === 'KILL_SWITCH_ACTIVE';

  return (
    <aside
      className={cn(
        'relative z-30 h-full shrink-0 flex flex-col border-r border-line bg-panel no-select transition-[width] duration-200 ease-out',
        showExpanded ? 'w-[176px]' : 'w-[52px]'
      )}
      aria-label={tr('Navigation principale')}
    >
      <div className={cn('h-12 flex items-center border-b border-line shrink-0', showExpanded ? 'px-3 gap-2' : 'justify-center')}>
        <img
          src="/logo.png"
          alt="MarketSuperBot"
          width={28}
          height={28}
          className="w-7 h-7 rounded-lg border border-acc/30 shadow-[0_0_12px_rgba(59,130,246,0.25)] shrink-0 object-cover"
        />
        {showExpanded && (
          <div className="min-w-0">
            <div className="text-[11px] font-semibold tracking-wide leading-none">MARKETSUPERBOT</div>
            <div className="text-[9px] text-dim font-mono mt-1 leading-none">{tr('QUANT TERMINAL')}</div>
          </div>
        )}
      </div>

      <nav className="flex-1 min-h-0 py-2 flex flex-col gap-1 px-1.5">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeView === item.id;
          const label = tr(item.label);
          const hint = tr(item.hint);
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveView(item.id)}
              title={`${label} — ${hint} (${item.shortcut})`}
              className={cn(
                'group relative h-9 rounded-lg flex items-center transition-colors duration-150 outline-none',
                showExpanded ? 'px-2.5 gap-2.5' : 'justify-center',
                active
                  ? 'bg-acc/15 text-txt shadow-[inset_2px_0_0_0_#3B82F6]'
                  : 'text-mut hover:text-txt hover:bg-white/[0.04]'
              )}
            >
              <span className="relative shrink-0">
                <Icon className={cn('w-[17px] h-[17px]', active && 'text-acc')} />
                {item.id === 'risk' && killActive && (
                  <span className="absolute -top-1 -right-1 w-2 h-2 rounded-full bg-bad animate-dot-pulse" />
                )}
              </span>
              {showExpanded ? (
                <span className="text-xs font-medium truncate">{label}</span>
              ) : (
                <span className="pointer-events-none absolute left-full ml-2 z-50 hidden group-hover:flex items-center whitespace-nowrap rounded-md border border-lineStrong bg-card px-2 py-1 text-[11px] font-medium text-txt shadow-2xl">
                  {label}
                  <span className="ml-2 text-[10px] text-dim font-mono">{item.shortcut}</span>
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <div className="p-1.5 border-t border-line shrink-0 flex flex-col gap-1">
        {showExpanded ? (
          <div className="flex items-center gap-1" role="group" aria-label={tr('Langue')}>
            {LANGS.map((code) => (
              <button
                key={code}
                type="button"
                onClick={() => setLang(code)}
                aria-pressed={lang === code}
                title={code === 'fr' ? tr('Passer en français') : tr('Passer en anglais')}
                className={cn(
                  'flex-1 h-7 rounded-md text-[10px] font-mono font-semibold uppercase transition-colors duration-150 border',
                  lang === code
                    ? 'bg-acc/15 text-acc border-acc/30'
                    : 'text-mut border-transparent hover:text-txt hover:bg-white/[0.04]'
                )}
              >
                {code}
              </button>
            ))}
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setLang(lang === 'fr' ? 'en' : 'fr')}
            aria-label={tr('Langue')}
            title={lang === 'fr' ? tr('Passer en anglais') : tr('Passer en français')}
            className="w-full h-7 rounded-lg flex items-center justify-center text-[10px] font-mono font-semibold text-mut hover:text-txt hover:bg-white/[0.04] transition-colors duration-150 border border-line"
          >
            {lang.toUpperCase()}
          </button>
        )}
        {!narrow && (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            title={expanded ? tr('Rétracter la barre latérale') : tr('Déployer la barre latérale')}
            className={cn(
              'w-full h-8 rounded-lg flex items-center text-mut hover:text-txt hover:bg-white/[0.04] transition-colors duration-150',
              showExpanded ? 'px-2.5 gap-2.5' : 'justify-center'
            )}
          >
            {showExpanded ? <ChevronLeft className="w-4 h-4 shrink-0" /> : <ChevronRight className="w-4 h-4 shrink-0" />}
            {showExpanded && <span className="text-[11px]">{tr('Rétracter')}</span>}
          </button>
        )}
      </div>
    </aside>
  );
}
