/**
 * Internationalisation légère du dashboard (FR / EN), sans dépendance externe.
 *
 * - Les textes français restent dans le code, encapsulés dans tr(...) pour les chaînes fixes
 *   ou tf(...) avec variables {x} pour les chaînes dynamiques.
 * - Le dictionnaire `i18n.en.ts` associe chaque texte français à sa traduction anglaise ;
 *   toute clé absente retombe automatiquement sur le français.
 * - Ordre de résolution de la langue : ?lang=fr|en (URL) > localStorage (msb.lang) > navigateur > fr.
 * - `setLang` persiste le choix (localStorage + URL) et notifie les composants abonnés via `useLang()`.
 */
import { useSyncExternalStore } from 'react';
import { EN } from './i18n.en';

export type Lang = 'fr' | 'en';

const STORAGE_KEY = 'msb.lang';

export function normalizeLang(value: string | null | undefined): Lang | null {
  if (!value) return null;
  const v = String(value).trim().toLowerCase();
  if (v === 'fr' || v.startsWith('fr-') || v.startsWith('fr_')) return 'fr';
  if (v === 'en' || v.startsWith('en-') || v.startsWith('en_')) return 'en';
  return null;
}

function detectInitialLang(): Lang {
  if (typeof window !== 'undefined') {
    try {
      const fromQuery = normalizeLang(new URLSearchParams(window.location.search).get('lang'));
      if (fromQuery) return fromQuery;
    } catch {
      /* URL illisible : on continue */
    }
    try {
      const stored = normalizeLang(window.localStorage.getItem(STORAGE_KEY));
      if (stored) return stored;
    } catch {
      /* localStorage indisponible (mode privé strict) */
    }
  }
  if (typeof navigator !== 'undefined') {
    const nav = navigator.language || (navigator.languages && navigator.languages[0]) || '';
    const fromNav = normalizeLang(nav);
    if (fromNav) return fromNav;
  }
  return 'fr';
}

let currentLang: Lang = detectInitialLang();
const listeners = new Set<() => void>();

function applyToDocument(lang: Lang): void {
  if (typeof document === 'undefined') return;
  document.documentElement.lang = lang;
  document.title =
    lang === 'en' ? 'MARKETSUPERBOT — Exness Real Cent Dashboard' : 'MARKETSUPERBOT — Dashboard Exness Real Cent';
}

applyToDocument(currentLang);

export function getLang(): Lang {
  return currentLang;
}

export function setLang(lang: Lang): void {
  if (lang !== 'fr' && lang !== 'en') return;
  if (lang === currentLang) return;
  currentLang = lang;
  applyToDocument(lang);
  try {
    window.localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    /* ignore */
  }
  try {
    const url = new URL(window.location.href);
    url.searchParams.set('lang', lang);
    window.history.replaceState(null, '', url.toString());
  } catch {
    /* ignore */
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Hook React : s'abonne aux changements de langue (re-rend le composant appelant et ses enfants). */
export function useLang(): Lang {
  return useSyncExternalStore(subscribe, getLang, getLang);
}

/** Traduit un texte français vers la langue active (retourne le français si absent du dictionnaire). */
export function tr(fr: string): string {
  if (currentLang !== 'en') return fr;
  return EN[fr] ?? fr;
}

/** Traduit un texte à trous : par exemple « Toutes ({n}) » avec n = 3 donne « All (3) » en anglais. */
export function tf(fr: string, vars: Record<string, string | number | null | undefined>): string {
  let out = tr(fr);
  for (const [key, value] of Object.entries(vars)) {
    out = out.split(`{${key}}`).join(value === null || value === undefined ? '' : String(value));
  }
  return out;
}
