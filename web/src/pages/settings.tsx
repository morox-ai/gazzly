import { requestRedirect } from 'waku/router/server';
import { Button } from '../components/button';
import { InterestsForm } from '../components/interests-form';
import { LearnedTaste } from '../components/learned-taste';
import { Page } from '../components/page';
import { Row } from '../components/row';
import { TimezoneForm } from '../components/timezone-form';
import { Unavailable } from '../components/unavailable';
import { fetchMe, fetchProfile } from '../lib/api';
import { listTimezones } from '../lib/timezones';

export default async function SettingsPage() {
  const [me, profile] = await Promise.all([fetchMe(), fetchProfile()]);
  if (me.status === 'signed-out') {
    requestRedirect('/');
    return null;
  }
  if (me.status !== 'ok' || profile.status !== 'ok') return <Unavailable path="/settings" />;

  const timezone = me.data.timezone ?? 'UTC';
  const { interests, learned } = profile.data;

  return (
    <Page title="Настройки" current="/settings">
      <Row title="Интересы">
        {interests ? (
          <InterestsForm initial={interests} />
        ) : (
          <p>
            Интересов пока нет.{' '}
            <a href="/" className="underline underline-offset-4">
              Расскажи о них
            </a>
            , и соберётся первый выпуск.
          </p>
        )}
      </Row>
      <Row title="Выученный вкус">
        <LearnedTaste initial={learned} />
      </Row>
      <Row title="Часовой пояс">
        <TimezoneForm initial={timezone} timezones={listTimezones(timezone, new Date())} />
      </Row>
      <Row title="Аккаунт">
        <p className="wrap-break-word">{me.data.email}</p>
        <form method="post" action="/api/auth/logout" className="mt-3">
          <Button type="submit">Выйти</Button>
        </form>
      </Row>
    </Page>
  );
}

export const getConfig = async () => ({ render: 'dynamic' }) as const;
