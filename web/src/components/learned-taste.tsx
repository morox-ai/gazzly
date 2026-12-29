'use client';

import { useRef, useState } from 'react';
import { send } from '../lib/send';
import { ConfirmAction } from './confirm-action';
import { Status } from './status';

export const LearnedTaste = ({ initial }: { initial: string }) => {
  const [learned, setLearned] = useState(initial);
  const [message, setMessage] = useState('');
  const status = useRef<HTMLParagraphElement>(null);

  const forget = () => {
    setLearned('');
    setMessage('Готово. Вкус начнёт складываться заново с новых реакций.');
    status.current?.focus();
  };

  return (
    <>
      {learned ? (
        <>
          <p className="text-soft text-base">Это Gazzly понял по твоим реакциям и открытым новостям.</p>
          <p className="mt-3 mb-5 wrap-break-word whitespace-pre-line">{learned}</p>
          <ConfirmAction
            label="Забыть"
            name="Забыть выученный вкус"
            question="Gazzly забудет этот список и перестанет учитывать все прошлые реакции. Вернуть их не получится."
            request={() => send('DELETE', '/api/profile/learned')}
            onDone={forget}
          />
        </>
      ) : message ? null : (
        <p>Пока пусто. Ставь 👍 и 👎 новостям, и здесь появится, что тебе нравится, а что нет.</p>
      )}
      <Status ref={status} message={message} />
    </>
  );
};
