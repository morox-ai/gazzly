import type { PageProps } from 'waku/router';
import { requestRedirect } from 'waku/router/server';
import { Cover } from '../../components/cover';
import { EditionView } from '../../components/edition-view';
import { Unavailable } from '../../components/unavailable';
import { type Answer, type Edition, fetchEdition } from '../../lib/api';
import { isDate } from '../../lib/dates';

const ArchiveLink = ({ children }: { children: string }) => (
  <a href="/archive" className="underline underline-offset-4">
    {children}
  </a>
);

export default async function ArchivedEditionPage({ params }: PageProps<'/archive/[date]'>) {
  const edition: Answer<Edition> = isDate(params.date) ? await fetchEdition(params.date) : { status: 'missing' };
  if (edition.status === 'signed-out') {
    requestRedirect('/');
    return null;
  }
  if (edition.status === 'unavailable') return <Unavailable path={`/archive/${params.date}`} />;
  if (edition.status === 'missing') {
    return (
      <Cover headline="В этот день выпуска не было" isSignedIn>
        <title>Выпуска нет — Gazzly</title>
        <p className="text-lg">
          <ArchiveLink>Посмотреть все выпуски</ArchiveLink>
        </p>
      </Cover>
    );
  }

  return (
    <EditionView edition={edition.data} ending="Конец выпуска">
      <ArchiveLink>Другие выпуски</ArchiveLink>
    </EditionView>
  );
}

export const getConfig = async () => ({ render: 'dynamic' }) as const;
