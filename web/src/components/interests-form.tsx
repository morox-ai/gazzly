'use client';

import { type FormEvent, useRef } from 'react';
import type { Profile } from '../lib/api';
import { interestsProblem, MAX_INTERESTS } from '../lib/interests';
import { send } from '../lib/send';
import { Button } from './button';
import { Status } from './status';
import { useRequest } from './use-request';

export const InterestsForm = ({ initial }: { initial: string }) => {
  const field = useRef<HTMLTextAreaElement>(null);
  const { isBusy, message, setMessage, run } = useRequest();

  const save = (event: FormEvent) => {
    event.preventDefault();
    const interests = field.current?.value ?? '';
    const problem = interestsProblem(interests);
    if (problem) {
      setMessage(problem);
      field.current?.focus();
      return;
    }
    void run(
      () => send<Profile>('PUT', '/api/profile', { interests }),
      () => 'Сохранено. Следующий выпуск соберётся по новым интересам.',
    );
  };

  return (
    <form onSubmit={save}>
      <textarea
        ref={field}
        defaultValue={initial}
        maxLength={MAX_INTERESTS}
        readOnly={isBusy}
        rows={4}
        aria-label="Интересы"
        onChange={() => setMessage('')}
        className="field text-story field-sizing-content min-h-[6lh] px-4 py-3"
      />
      <Button type="submit" isBusy={isBusy} className="mt-3">
        Сохранить интересы
      </Button>
      <Status message={message} />
    </form>
  );
};
