'use client';

import { useRef, useState } from 'react';
import { explain, type Reply } from '../lib/send';

export const useRequest = () => {
  const isRunning = useRef(false);
  const [isBusy, setIsBusy] = useState(false);
  const [message, setMessage] = useState('');

  const run = async <T>(request: () => Promise<Reply<T>>, finish: (data: T) => string) => {
    if (isRunning.current) return;
    isRunning.current = true;
    setIsBusy(true);
    setMessage('');
    const reply = await request();
    isRunning.current = false;
    setIsBusy(false);
    setMessage(reply.status === 'ok' ? finish(reply.data) : explain(reply.reason));
  };

  return { isBusy, message, setMessage, run };
};
