'use client';

import { useEffect, useId, useRef, useState } from 'react';
import type { Reply } from '../lib/send';
import { Button } from './button';
import { Status } from './status';
import { useRequest } from './use-request';

type ConfirmActionProps = {
  label: string;
  name?: string;
  question: string;
  request: () => Promise<Reply<unknown>>;
  onDone: () => void;
};

export const ConfirmAction = ({ label, name = label, question, request, onDone }: ConfirmActionProps) => {
  const [isAsking, setIsAsking] = useState(false);
  const { isBusy, message, setMessage, run } = useRequest();
  const wasAsking = useRef(false);
  const opener = useRef<HTMLButtonElement>(null);
  const refusal = useRef<HTMLButtonElement>(null);
  const questionId = useId();

  useEffect(() => {
    if (isAsking) refusal.current?.focus();
    else if (wasAsking.current) opener.current?.focus();
    wasAsking.current = isAsking;
  }, [isAsking]);

  const confirm = () =>
    run(request, () => {
      onDone();
      return '';
    });

  const cancel = () => {
    if (isBusy) return;
    setMessage('');
    setIsAsking(false);
  };

  if (!isAsking) {
    return (
      <Button ref={opener} look="quiet" aria-label={name} onClick={() => setIsAsking(true)}>
        {label}
      </Button>
    );
  }
  return (
    <div role="group" aria-labelledby={questionId}>
      <p id={questionId}>{question}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button look="quiet" isBusy={isBusy} onClick={confirm}>
          {label}
        </Button>
        <Button ref={refusal} look="quiet" isBusy={isBusy} onClick={cancel}>
          Оставить
        </Button>
      </div>
      <Status message={message} />
    </div>
  );
};
