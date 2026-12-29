import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { ChevronRight, ChevronsDownUp, ChevronsUpDown, type LucideIcon } from 'lucide-react';
import { cn } from '@/lib/format';

/**
 * Sections repliables du dashboard.
 *
 * Chaque section mémorise son état ouvert/replié dans localStorage sous
 * `msb.section.<id>` : l'utilisateur retrouve la même mise en page après
 * rechargement (et l'état survit aux mises à jour du frontend).
 */

const STORAGE_PREFIX = 'msb.section.';
const listeners = new Map<string, Set<(open: boolean) => void>>();

function readStoredOpen(id: string, fallback: boolean): boolean {
  try {
    const raw = window.localStorage.getItem(STORAGE_PREFIX + id);
    if (raw === '1') return true;
    if (raw === '0') return false;
  } catch {
    /* localStorage indisponible (mode privé strict) : on garde le défaut */
  }
  return fallback;
}

/** Ouvre ou replie une section (persisté) et notifie les instances montées. */
export function setSectionOpen(id: string, open: boolean): void {
  try {
    window.localStorage.setItem(STORAGE_PREFIX + id, open ? '1' : '0');
  } catch {
    /* ignore */
  }
  listeners.get(id)?.forEach((fn) => fn(open));
}

/** Ouvre ou replie plusieurs sections d'un coup (boutons « Tout réduire / développer »). */
export function setAllSectionsOpen(open: boolean, ids?: string[]): void {
  const target = ids ?? Array.from(listeners.keys());
  target.forEach((id) => setSectionOpen(id, open));
}

function useSectionOpen(id: string, defaultOpen: boolean) {
  const [open, setOpenState] = useState<boolean>(() => readStoredOpen(id, defaultOpen));

  useEffect(() => {
    const fn = (value: boolean) => setOpenState(value);
    let set = listeners.get(id);
    if (!set) {
      set = new Set();
      listeners.set(id, set);
    }
    set.add(fn);
    setOpenState(readStoredOpen(id, defaultOpen));
    return () => {
      set?.delete(fn);
      if (set && set.size === 0) listeners.delete(id);
    };
  }, [id, defaultOpen]);

  const toggle = useCallback(() => {
    setSectionOpen(id, !open);
  }, [id, open]);

  return { open, toggle };
}

export interface CollapsibleSectionProps {
  /** Identifiant stable (persistance de l'état ouvert/replié). */
  id: string;
  title: string;
  icon?: LucideIcon;
  /** Élément court affiché à côté du titre (compteur, chip…). */
  badge?: ReactNode;
  /** Texte secondaire discret à côté du titre. */
  meta?: ReactNode;
  /** Contrôles à droite du header (filtres, actions) — hors du bouton de repli. */
  actions?: ReactNode;
  defaultOpen?: boolean;
  headingLevel?: 1 | 2 | 3;
  /** Classes toujours appliquées à la section. */
  className?: string;
  /** Classes appliquées uniquement quand la section est ouverte. */
  openClassName?: string;
  /** Classes appliquées uniquement quand la section est repliée. */
  closedClassName?: string;
  headerClassName?: string;
  bodyClassName?: string;
  children: ReactNode;
}

export function CollapsibleSection({
  id,
  title,
  icon: Icon,
  badge,
  meta,
  actions,
  defaultOpen = true,
  headingLevel = 2,
  className,
  openClassName,
  closedClassName,
  headerClassName,
  bodyClassName,
  children,
}: CollapsibleSectionProps) {
  const { open, toggle } = useSectionOpen(id, defaultOpen);
  const HeadingTag = (headingLevel === 1 ? 'h1' : headingLevel === 3 ? 'h3' : 'h2') as 'h1' | 'h2' | 'h3';
  const bodyId = `section-body-${id}`;
  const titleId = `section-title-${id}`;

  return (
    <section
      className={cn('panel', className, open ? openClassName : closedClassName)}
      data-section-id={id}
      data-section-open={open ? 'true' : 'false'}
      aria-labelledby={titleId}
    >
      <div
        className={cn(
          'panel-header',
          headerClassName ?? 'h-auto min-h-9 flex-wrap gap-x-3 gap-y-1.5 py-1.5',
          !open && 'border-b-0'
        )}
      >
        <HeadingTag id={titleId} className="min-w-[170px] flex-1">
          <button
            type="button"
            onClick={toggle}
            aria-expanded={open}
            aria-controls={bodyId}
            title={open ? 'Réduire la section' : 'Développer la section'}
            className="group flex w-full min-w-0 items-center gap-2 rounded-md py-0.5 -my-0.5 text-left cursor-pointer"
          >
            <ChevronRight
              className={cn(
                'w-3.5 h-3.5 shrink-0 text-mut transition-transform duration-150 group-hover:text-txt',
                open && 'rotate-90'
              )}
              aria-hidden="true"
            />
            {Icon && <Icon className="w-4 h-4 text-acc shrink-0" aria-hidden="true" />}
            <span
              className={cn(
                'text-xs font-semibold uppercase tracking-wider leading-snug transition-colors',
                open ? 'text-txt' : 'text-mut group-hover:text-txt'
              )}
            >
              {title}
            </span>
            {badge}
            {meta}
            <span className="sr-only">{open ? '— réduire la section' : '— développer la section'}</span>
          </button>
        </HeadingTag>
        {actions && <div className="flex items-center gap-1.5 flex-wrap justify-start sm:justify-end">{actions}</div>}
      </div>
      {open && (
        <div id={bodyId} className={bodyClassName}>
          {children}
        </div>
      )}
    </section>
  );
}

/** Boutons « Tout réduire / Tout développer » pour une page à plusieurs sections. */
export function SectionControls({ ids, className }: { ids: string[]; className?: string }) {
  return (
    <div className={cn('flex items-center gap-1.5', className)} role="group" aria-label="Replier ou déplier les sections de la page">
      <button
        type="button"
        onClick={() => setAllSectionsOpen(false, ids)}
        className="btn-ghost h-6 px-2 text-[10.5px]"
        title="Réduire toutes les sections de la page"
      >
        <ChevronsDownUp className="w-3.5 h-3.5" aria-hidden="true" />
        Tout réduire
      </button>
      <button
        type="button"
        onClick={() => setAllSectionsOpen(true, ids)}
        className="btn-ghost h-6 px-2 text-[10.5px]"
        title="Développer toutes les sections de la page"
      >
        <ChevronsUpDown className="w-3.5 h-3.5" aria-hidden="true" />
        Tout développer
      </button>
    </div>
  );
}
