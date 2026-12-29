'use client';

import { type ReactNode, useEffect, useRef, useState } from 'react';
import { Button } from './button';

export const ShowMore = ({ count, children }: { count: number; children: ReactNode }) => {
  const [isOpen, setIsOpen] = useState(false);
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (isOpen) list.current?.querySelector('a')?.focus({ preventScroll: true });
  }, [isOpen]);

  if (isOpen) {
    return (
      <div ref={list} className="mt-[22px] space-y-[22px]">
        {children}
      </div>
    );
  }
  return (
    <Button onClick={() => setIsOpen(true)} className="mt-5">
      Показать ещё {count}
    </Button>
  );
};
