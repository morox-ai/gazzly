import { Cover } from './cover';

export const Unavailable = ({ path }: { path: string }) => (
  <Cover headline="Gazzly сейчас не отвечает" isSignedIn>
    <title>Gazzly не отвечает</title>
    <p className="max-w-[60ch] text-lg">
      Не удалось получить данные. Подожди минуту и{' '}
      <a href={path} className="underline underline-offset-4">
        открой страницу снова
      </a>
      .
    </p>
  </Cover>
);
