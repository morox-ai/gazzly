import type { PageProps } from 'waku/router';
import { Cover } from '../../components/cover';
import { SignInForm } from '../../components/sign-in-form';

export default async function JoinPage({ params, query }: PageProps<'/join/[token]'>) {
  return (
    <Cover headline="Тебя пригласили в Gazzly">
      <title>Приглашение в Gazzly</title>
      <p className="mb-6 max-w-[60ch] text-lg">
        Каждый вечер в 20:00 здесь выходит выпуск новостей, собранный под твои интересы.
      </p>
      <SignInForm query={query} invite={params.token} />
    </Cover>
  );
}

export const getConfig = async () => ({ render: 'dynamic' }) as const;
