const TIMEOUT = 15_000;

const MESSAGES = new Map([
  ['signed_out', 'Вход больше не действует. Открой главную страницу и войди снова.'],
  ['unreachable', 'Сайт не отвечает или не пускает программы. Проверь адрес или попробуй другой сайт.'],
  ['no_news', 'Новостей по этому адресу не нашлось. Проверь его или укажи страницу, где есть лента новостей.'],
  ['limit', 'В списке уже 50 сайтов, это предел. Убери один из них, чтобы добавить новый.'],
  ['unsaved_reaction', 'Не все оценки сохранились. Поставь пропавшие ещё раз или собери выпуск без них.'],
  ['not_found', 'Этого сайта уже нет в списке. Обнови страницу.'],
]);

export type Reply<T> = { status: 'ok'; data: T } | { status: 'failed'; reason: string };

export const explain = (reason: string): string =>
  MESSAGES.get(reason) ?? 'Не получилось. Проверь соединение и попробуй ещё раз.';

const readReason = async (response: Response): Promise<string> => {
  if (response.status === 401) return 'signed_out';
  const body: unknown = await response.json().catch(() => null);
  return body && typeof body === 'object' && 'reason' in body ? String(body.reason) : 'unknown';
};

export const send = async <T>(
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string,
  body?: unknown,
  timeout = TIMEOUT,
): Promise<Reply<T>> => {
  try {
    const response = await fetch(path, {
      method,
      ...(body === undefined
        ? {}
        : { headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }),
      signal: AbortSignal.timeout(timeout),
    });
    if (!response.ok) return { status: 'failed', reason: await readReason(response) };
    return { status: 'ok', data: (response.status === 204 ? undefined : await response.json()) as T };
  } catch {
    return { status: 'failed', reason: 'unknown' };
  }
};
