import { useEffect, useRef, useState } from 'react';

export type FlashDirection = 'up' | 'down' | null;

/** Retourne une direction de flash (up/down) pendant ~550ms quand la valeur change. */
export function useValueFlash(value: number | null | undefined): FlashDirection {
  const prev = useRef<number | null | undefined>(value);
  const [flash, setFlash] = useState<FlashDirection>(null);

  useEffect(() => {
    if (value === null || value === undefined || prev.current === null || prev.current === undefined) {
      prev.current = value;
      return;
    }
    if (value === prev.current) return;
    const dir: FlashDirection = value > prev.current ? 'up' : 'down';
    prev.current = value;
    setFlash(dir);
    const timer = window.setTimeout(() => setFlash(null), 550);
    return () => window.clearTimeout(timer);
  }, [value]);

  return flash;
}
