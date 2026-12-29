import { getRequest } from 'waku/router/server';

const API_URL = process.env.API_URL ?? 'http://127.0.0.1:8000';
const TIMEOUT = 5000;

export type Me = {
  name: string;
  email: string;
  timezone: string | null;
};

export type Vote = 'up' | 'down';
export type DownReason = 'not_my_topic' | 'already_known' | 'weak';

export type Story = {
  id: number;
  text: string;
  language: string;
  url: string;
  source: string;
  other_sources: number;
  size: 'lead' | 'large' | 'text';
  vote: Vote | null;
  reason: DownReason | null;
};

export type Edition = {
  date: string;
  published_at: string;
  stories: Story[];
  sites: { site: string; stories: Story[] }[];
};

export type Profile = {
  interests: string;
  learned: string;
};

export type Source = {
  id: number;
  url: string;
  site: string;
  title: string;
  last_fetched_at: string | null;
  last_error: string | null;
};

export type SourcePreview = {
  site: string;
  title: string;
  items: { title: string; url: string }[];
};

export type Answer<T> =
  | { status: 'ok'; data: T }
  | { status: 'signed-out' }
  | { status: 'missing' }
  | { status: 'unavailable' };

const load = async <T>(path: string): Promise<Answer<T>> => {
  const cookie = getRequest().headers.get('cookie');
  if (!cookie) return { status: 'signed-out' };
  try {
    const response = await fetch(`${API_URL}${path}`, {
      headers: { cookie },
      signal: AbortSignal.timeout(TIMEOUT),
    });
    if (response.status === 401) return { status: 'signed-out' };
    if (response.status === 404) return { status: 'missing' };
    if (!response.ok) throw new Error(`API answered ${response.status}`);
    return { status: 'ok', data: (await response.json()) as T };
  } catch (error) {
    console.error(`Loading ${path} failed:`, error);
    return { status: 'unavailable' };
  }
};

export const fetchMe = () => load<Me>('/api/me');
export const fetchLatestEdition = () => load<Edition>('/api/editions/latest');
export const fetchEdition = (date: string) => load<Edition>(`/api/editions/${date}`);
export const fetchEditionDates = () => load<string[]>('/api/editions');
export const fetchProfile = () => load<Profile>('/api/profile');
export const fetchOnboarding = () => load<Story[]>('/api/onboarding');
export const fetchSources = () => load<Source[]>('/api/sources');
