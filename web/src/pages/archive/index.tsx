import { requestRedirect } from 'waku/router/server';
import { Page } from '../../components/page';
import { Unavailable } from '../../components/unavailable';
import { fetchEditionDates } from '../../lib/api';
import { dayOf, groupByMonth, weekdayOf } from '../../lib/dates';

export default async function ArchivePage() {
  const dates = await fetchEditionDates();
  if (dates.status === 'signed-out') {
    requestRedirect('/');
    return null;
  }
  if (dates.status !== 'ok') return <Unavailable path="/archive" />;

  return (
    <Page title="Архив" current="/archive">
      {dates.data.length === 0 ? (
        <p className="mt-8 max-w-[60ch] text-lg">Здесь появятся прошлые выпуски. Первый ещё не вышел.</p>
      ) : null}
      {groupByMonth(dates.data).map(({ month, dates: days }) => (
        <section key={month} className="grid-12 mt-[clamp(40px,5vw,72px)] max-[760px]:block">
          <h2 className="font-display text-site sticky top-6 col-span-5 self-start font-bold max-[760px]:static max-[760px]:mb-3">
            {month}
          </h2>
          <ul className="col-start-6 -col-end-1">
            {days.map((day) => (
              <li key={day}>
                <a href={`/archive/${day}`} className="group flex min-h-11 items-baseline gap-3 py-1.5">
                  <span className="text-story underline-offset-4 group-hover:underline">{dayOf(day)}</span>
                  <span className="text-soft text-base">{weekdayOf(day)}</span>
                </a>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </Page>
  );
}

export const getConfig = async () => ({ render: 'dynamic' }) as const;
