'use client';

import { type FormEvent, useRef, useState } from 'react';
import type { Source, SourcePreview } from '../lib/api';
import { send } from '../lib/send';
import { sourceProblem } from '../lib/source-status';
import { Button } from './button';
import { ConfirmAction } from './confirm-action';
import { Row } from './row';
import { Status } from './status';
import { useRequest } from './use-request';

const SEARCH_TIMEOUT = 75_000;

type SourcesManagerProps = {
  initial: Source[];
  now: number;
};

export const SourcesManager = ({ initial, now }: SourcesManagerProps) => {
  const [sources, setSources] = useState(initial);
  const listed = useRef(initial);
  const [found, setFound] = useState<{ address: string; preview: SourcePreview }>();
  const [removed, setRemoved] = useState('');
  const field = useRef<HTMLInputElement>(null);
  const status = useRef<HTMLParagraphElement>(null);
  const removal = useRef<HTMLParagraphElement>(null);
  const { isBusy, message, setMessage, run } = useRequest();

  const change = (next: Source[]) => {
    listed.current = next;
    setSources(next);
  };

  const reset = () => {
    setFound(undefined);
    setMessage('');
  };

  const search = (event: FormEvent) => {
    event.preventDefault();
    if (isBusy) return;
    const address = field.current?.value.trim() ?? '';
    setFound(undefined);
    if (!address.includes('.')) {
      setMessage('Напиши адрес сайта целиком, например habr.com.');
      field.current?.focus();
      return;
    }
    void run(
      () => send<SourcePreview>('POST', '/api/sources/preview', { address }, SEARCH_TIMEOUT),
      (preview) => {
        setFound({ address, preview });
        return 'Новости нашлись. Проверь, те ли это заголовки.';
      },
    );
  };

  const add = (address: string) =>
    run(
      () => send<Source>('POST', '/api/sources', { address }, SEARCH_TIMEOUT),
      (source) => {
        setFound(undefined);
        if (field.current) field.current.value = '';
        status.current?.focus({ preventScroll: true });
        if (listed.current.some(({ id }) => id === source.id)) return `Сайт ${source.site} уже есть в списке.`;
        change([...listed.current, source]);
        setRemoved('');
        return `Сайт ${source.site} добавлен. Новости с него появятся в следующем выпуске.`;
      },
    );

  const remove = ({ id, site }: Source) => {
    change(listed.current.filter((source) => source.id !== id));
    setMessage('');
    setRemoved(`Сайт ${site} убран из списка.`);
    removal.current?.focus({ preventScroll: true });
  };

  return (
    <>
      <Row title="Добавить сайт">
        <form onSubmit={search}>
          <label htmlFor="address">Адрес сайта, раздела или ленты RSS</label>
          <div className="mt-2 flex flex-wrap gap-2">
            <input
              ref={field}
              id="address"
              type="text"
              inputMode="url"
              autoCapitalize="none"
              autoCorrect="off"
              autoComplete="off"
              spellCheck={false}
              maxLength={2000}
              readOnly={isBusy}
              onChange={reset}
              className="field min-h-12 flex-[1_1_240px] px-4"
            />
            <Button type="submit" isBusy={isBusy}>
              Найти новости
            </Button>
          </div>
        </form>
        <Status ref={status} message={isBusy ? 'Читаю сайт. Иногда это занимает до минуты.' : message} />
        {found ? (
          <div className="mt-6">
            <h3 className="font-display text-site font-bold wrap-break-word">{found.preview.site}</h3>
            <ul className="text-small mt-3 space-y-3">
              {found.preview.items.map(({ title, url }) => (
                <li key={url} className="wrap-break-word">
                  {title}
                </li>
              ))}
            </ul>
            <div className="mt-5 flex flex-wrap gap-2">
              <Button isBusy={isBusy} onClick={() => add(found.address)}>
                Добавить
              </Button>
              <Button
                look="quiet"
                isBusy={isBusy}
                onClick={() => {
                  if (isBusy) return;
                  reset();
                  field.current?.focus();
                }}
              >
                Не добавлять
              </Button>
            </div>
          </div>
        ) : null}
      </Row>
      <div className="mt-[clamp(56px,7vw,104px)]">
        <p className="max-w-[60ch] text-lg">
          {sources.length === 0
            ? 'Своих сайтов пока нет. Выпуск собирается из общего каталога изданий.'
            : 'Все новости с этих сайтов попадают в конец выпуска.'}
        </p>
        <Status ref={removal} message={removed} />
        {sources.map((source) => {
          const problem = sourceProblem(source, now);
          const hasTwins = sources.some(({ id, site }) => id !== source.id && site === source.site);
          const address = source.url.replace(/^https?:\/\//, '');
          return (
            <Row key={source.id} title={source.site}>
              {source.title === source.site ? null : <p className="wrap-break-word">{source.title}</p>}
              {hasTwins ? <p className="text-soft mt-1 text-base wrap-break-word">{address}</p> : null}
              {problem ? <p className="mt-1 text-base">{problem}</p> : null}
              <div className="mt-3">
                <ConfirmAction
                  label="Убрать"
                  name={`Убрать ${hasTwins ? address : source.site}`}
                  question="Gazzly перестанет собирать для тебя все новости с этого сайта."
                  request={async () => {
                    const reply = await send('DELETE', `/api/sources/${source.id}`);
                    return reply.status === 'failed' && reply.reason === 'not_found'
                      ? { status: 'ok', data: undefined }
                      : reply;
                  }}
                  onDone={() => remove(source)}
                />
              </div>
            </Row>
          );
        })}
      </div>
    </>
  );
};
