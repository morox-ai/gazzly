'use client';

import { type FormEvent, useRef } from 'react';
import type { Me } from '../lib/api';
import { send } from '../lib/send';
import type { Timezone } from '../lib/timezones';
import { Button } from './button';
import { Status } from './status';
import { useRequest } from './use-request';

export const TimezoneForm = ({ initial, timezones }: { initial: string; timezones: Timezone[] }) => {
  const field = useRef<HTMLSelectElement>(null);
  const { isBusy, message, setMessage, run } = useRequest();

  const save = (event: FormEvent) => {
    event.preventDefault();
    const timezone = field.current?.value;
    void run(
      () => send<Me>('PATCH', '/api/me', { timezone }),
      () => 'Сохранено. Выпуски будут выходить в 20:00 по этому поясу.',
    );
  };

  return (
    <form onSubmit={save}>
      <select
        ref={field}
        defaultValue={initial}
        disabled={isBusy}
        aria-label="Часовой пояс"
        onChange={() => setMessage('')}
        className="field min-h-12 px-3"
      >
        {timezones.map(({ name, label }) => (
          <option key={name} value={name}>
            {label}
          </option>
        ))}
      </select>
      <Button type="submit" isBusy={isBusy} className="mt-3">
        Сохранить пояс
      </Button>
      <Status message={message} />
    </form>
  );
};
