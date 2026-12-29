/**
 * État partagé des sections repliables (localStorage + notifications).
 *
 * Séparé des composants pour ne pas mélanger exports de composants et utilitaires
 * (règle eslint react-refresh/only-export-components).
 */

const STORAGE_PREFIX = 'msb.section.';
const listeners = new Map<string, Set<(open: boolean) => void>>();

export function readStoredOpen(id: string, fallback: boolean): boolean {
  try {
    const raw = window.localStorage.getItem(STORAGE_PREFIX + id);
    if (raw === '1') return true;
    if (raw === '0') return false;
  } catch {
    /* localStorage indisponible (mode privé strict) : on garde le défaut */
  }
  return fallback;
}

export function subscribeSection(id: string, fn: (open: boolean) => void): () => void {
  let set = listeners.get(id);
  if (!set) {
    set = new Set();
    listeners.set(id, set);
  }
  set.add(fn);
  return () => {
    set?.delete(fn);
    if (set && set.size === 0) listeners.delete(id);
  };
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
