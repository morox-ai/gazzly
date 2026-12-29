import type { Source } from './api';

const HOUR = 3_600_000;
const SILENCE = 3 * HOUR;
const AGO = new Intl.RelativeTimeFormat('ru');

const ago = (elapsed: number): string => {
  const hours = Math.floor(elapsed / HOUR);
  return hours < 48 ? AGO.format(-hours, 'hour') : AGO.format(-Math.floor(hours / 24), 'day');
};

export const sourceProblem = (source: Source, now: number): string | undefined => {
  if (!source.last_error) return undefined;
  if (!source.last_fetched_at) return 'Пока не удалось прочитать этот сайт. Попытки продолжаются.';
  const elapsed = now - Date.parse(source.last_fetched_at);
  if (elapsed < SILENCE) return undefined;
  return `Сайт перестал отвечать. Последний раз удалось прочитать его ${ago(elapsed)}.`;
};
