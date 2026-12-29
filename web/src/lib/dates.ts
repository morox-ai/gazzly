import { NBSP } from './text';

const DAY = new Intl.DateTimeFormat('ru', { day: 'numeric', month: 'long', timeZone: 'UTC' });
const WEEKDAY = new Intl.DateTimeFormat('ru', { weekday: 'long', timeZone: 'UTC' });
const MONTH = new Intl.DateTimeFormat('ru', { month: 'long', timeZone: 'UTC' });
const PUBLISH_HOUR = 20;

const parse = (date: string): Date => new Date(`${date}T00:00:00Z`);
const capitalize = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

export const isDate = (value: string): boolean =>
  /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(parse(value).getTime());

export const dayOf = (date: string): string => DAY.format(parse(date)).replace(' ', NBSP);
export const weekdayOf = (date: string): string => WEEKDAY.format(parse(date)).replace(' ', NBSP);
export const fullDay = (date: string): string => `${capitalize(weekdayOf(date))}, ${dayOf(date)}`;

export const groupByMonth = (dates: string[]): { month: string; dates: string[] }[] =>
  [...Map.groupBy(dates, (date) => date.slice(0, 7))].map(([key, group]) => ({
    month: `${capitalize(MONTH.format(parse(`${key}-01`)))} ${key.slice(0, 4)}`,
    dates: group,
  }));

export const nextEdition = (latest: string, timezone: string | null, now: Date): string => {
  const local = Object.fromEntries(
    new Intl.DateTimeFormat('en', {
      timeZone: timezone ?? 'UTC',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      hourCycle: 'h23',
    })
      .formatToParts(now)
      .map(({ type, value }) => [type, value]),
  );
  const today = `${local.year}-${local.month}-${local.day}`;
  if (latest >= today) return 'Следующий выпуск выйдет завтра в 20:00.';
  if (Number(local.hour) < PUBLISH_HOUR) return 'Следующий выпуск выйдет сегодня в 20:00.';
  return 'Сегодняшний выпуск ещё собирается. Загляни чуть позже.';
};
