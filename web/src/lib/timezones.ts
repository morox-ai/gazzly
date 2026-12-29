export type Timezone = { name: string; label: string };

const offsetOf = (timeZone: string, now: Date): string =>
  new Intl.DateTimeFormat('en', { timeZone, timeZoneName: 'shortOffset' })
    .formatToParts(now)
    .find(({ type }) => type === 'timeZoneName')
    ?.value.replace('GMT', 'UTC') ?? '';

export const listTimezones = (current: string, now: Date): Timezone[] =>
  [...new Set(['UTC', current, ...Intl.supportedValuesOf('timeZone')])].sort().map((name) => ({
    name,
    label: name === 'UTC' ? name : `${name.replaceAll('_', ' ')}, ${offsetOf(name, now)}`,
  }));
