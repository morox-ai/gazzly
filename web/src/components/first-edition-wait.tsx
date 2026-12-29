'use client';

import { useEffect } from 'react';

const INTERVAL = 15_000;

export const FirstEditionWait = () => {
  useEffect(() => {
    const check = async () => {
      if (document.hidden) return;
      try {
        const response = await fetch('/api/editions', { signal: AbortSignal.timeout(INTERVAL) });
        const isReady = response.ok && ((await response.json()) as string[]).length > 0;
        if (isReady || response.status === 401) window.location.reload();
      } catch {
        return;
      }
    };
    const timer = setInterval(check, INTERVAL);
    document.addEventListener('visibilitychange', check);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', check);
    };
  }, []);

  return null;
};
