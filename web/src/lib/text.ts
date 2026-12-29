export const NBSP = '\u00a0';

export const bindShortWords = (text: string): string =>
  text
    .replace(/(?<=^|[\s«“„"(])(\p{L}{1,2})\s+(?=\S)/gu, `$1${NBSP}`)
    .replace(/(\d)\s+(?=\p{L})/gu, `$1${NBSP}`)
    .replace(/\s+(?=[—–]\s)/g, NBSP);

const RULES = new Intl.PluralRules('ru');

export const plural = (count: number, one: string, few: string, many: string): string => {
  const rule = RULES.select(count);
  if (rule === 'one') return one;
  return rule === 'few' ? few : many;
};
