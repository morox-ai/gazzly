const MESSAGES = new Map([
  ['setup', 'Вход через Google ещё не настроен. Добавь ключи Google в файл .env и перезапусти сервис.'],
  ['invite', 'Этого аккаунта ещё нет в Gazzly. Открой ссылку-приглашение и войди по ней.'],
  ['expired', 'Вход занял слишком много времени. Попробуй ещё раз, а если входишь впервые, снова открой ссылку-приглашение.'],
  ['cancelled', 'Вход отменён. Можно попробовать ещё раз.'],
  ['google', 'Google не подтвердил вход. Попробуй ещё раз.'],
]);

export const loginError = (query = ''): string | undefined =>
  MESSAGES.get(new URLSearchParams(query).get('error') ?? '');
