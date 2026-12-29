import { Cover } from '../components/cover';

export default async function NotFoundPage() {
  return (
    <Cover headline="Такой страницы нет">
      <title>Страница не найдена — Gazzly</title>
      <p className="text-lg">
        <a href="/" className="underline underline-offset-4">
          Открыть последний выпуск
        </a>
      </p>
    </Cover>
  );
}

export const getConfig = async () => ({ render: 'static' }) as const;
