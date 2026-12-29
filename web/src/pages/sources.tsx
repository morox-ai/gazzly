import { requestRedirect } from 'waku/router/server';
import { Page } from '../components/page';
import { SourcesManager } from '../components/sources-manager';
import { Unavailable } from '../components/unavailable';
import { fetchSources } from '../lib/api';

export default async function SourcesPage() {
  const sources = await fetchSources();
  if (sources.status === 'signed-out') {
    requestRedirect('/');
    return null;
  }
  if (sources.status !== 'ok') return <Unavailable path="/sources" />;

  return (
    <Page title="Мои источники" current="/sources">
      <SourcesManager initial={sources.data} now={Date.now()} />
    </Page>
  );
}

export const getConfig = async () => ({ render: 'dynamic' }) as const;
