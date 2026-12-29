import type { PageProps } from 'waku/router';
import { Cover } from '../components/cover';
import { EditionView } from '../components/edition-view';
import { FirstEditionWait } from '../components/first-edition-wait';
import { Onboarding } from '../components/onboarding';
import { SignInForm } from '../components/sign-in-form';
import { Unavailable } from '../components/unavailable';
import { fetchLatestEdition, fetchMe, fetchOnboarding, fetchProfile } from '../lib/api';
import { nextEdition } from '../lib/dates';

export default async function HomePage({ query }: PageProps<'/'>) {
  const [me, edition] = await Promise.all([fetchMe(), fetchLatestEdition()]);

  if (me.status === 'signed-out') {
    return (
      <Cover headline="Всё, что тебе интересно за день, в одном выпуске">
        <title>Gazzly</title>
        <SignInForm query={query} />
      </Cover>
    );
  }

  if (me.status !== 'ok') return <Unavailable path="/" />;

  if (edition.status === 'ok') {
    return (
      <EditionView edition={edition.data} ending="На сегодня всё">
        <p>{nextEdition(edition.data.date, me.data.timezone, new Date())}</p>
      </EditionView>
    );
  }

  if (edition.status !== 'missing') return <Unavailable path="/" />;

  const profile = await fetchProfile();
  if (profile.status !== 'ok') return <Unavailable path="/" />;

  if (!profile.data.interests) {
    const onboarding = await fetchOnboarding();
    if (onboarding.status !== 'ok') return <Unavailable path="/" />;
    return (
      <>
        <title>Знакомство — Gazzly</title>
        <Onboarding stories={onboarding.data} />
      </>
    );
  }

  return (
    <Cover headline="Первый выпуск собирается" isSignedIn>
      <title>Первый выпуск собирается — Gazzly</title>
      <p className="max-w-[60ch] text-lg">
        Обычно это занимает несколько минут. Выпуск откроется здесь сам, а следующие будут выходить каждый вечер в 20:00.
      </p>
      <FirstEditionWait />
    </Cover>
  );
}

export const getConfig = async () => ({ render: 'dynamic' }) as const;
