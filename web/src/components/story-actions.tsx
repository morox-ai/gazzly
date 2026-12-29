'use client';

import type { ReactNode } from 'react';
import type { DownReason, Vote } from '../lib/api';
import { type Reaction, useReaction } from './use-reaction';

const VOTES: { value: Vote; emoji: string; label: string }[] = [
  { value: 'up', emoji: '👍', label: 'Интересно' },
  { value: 'down', emoji: '👎', label: 'Неинтересно' },
];

const REASONS: { value: DownReason; label: string }[] = [
  { value: 'not_my_topic', label: 'Не моя тема' },
  { value: 'already_known', label: 'Уже знаю' },
  { value: 'weak', label: 'Слабая новость' },
];

type StoryActionsProps = {
  id: number;
  initial: Reaction;
  children: ReactNode;
};

export const StoryActions = ({ id, initial, children }: StoryActionsProps) => {
  const { shown, hasFailed, change } = useReaction(id, initial);
  const isDown = shown.vote === 'down';

  return (
    <>
      <div className="flex items-center gap-3.5">
        {children}
        <div className="ml-0.5 flex">
          {VOTES.map(({ value, emoji, label }) => (
            <button
              key={value}
              type="button"
              aria-pressed={shown.vote === value}
              aria-label={label}
              title={label}
              onClick={() => change({ vote: shown.vote === value ? null : value, reason: null })}
              className="group grid size-11 place-items-center rounded-full"
            >
              <span
                aria-hidden="true"
                className="group-aria-pressed:bg-vote grid size-9 place-items-center rounded-full text-[18px] leading-none opacity-80 [filter:var(--vote-rest)] transition-[background-color,opacity,scale] duration-200 group-hover:opacity-100 group-active:scale-[0.86] group-aria-pressed:opacity-100 group-aria-pressed:[filter:none]"
              >
                {emoji}
              </span>
            </button>
          ))}
        </div>
      </div>
      {hasFailed ? (
        <p role="alert" className="mt-1 text-[15px]">
          Не получилось сохранить реакцию. Попробуй ещё раз.
        </p>
      ) : null}
      <div
        inert={!isDown}
        className={`grid transition-[grid-template-rows,opacity] duration-200 ease-out ${isDown ? 'grid-rows-[1fr]' : 'grid-rows-[0fr] opacity-0'}`}
      >
        <div role="group" aria-label="Что не так с новостью" className="flex min-h-0 flex-wrap gap-x-2 overflow-hidden">
          {REASONS.map(({ value, label }) => (
            <button
              key={value}
              type="button"
              aria-pressed={shown.reason === value}
              onClick={() => change({ vote: 'down', reason: shown.reason === value ? null : value })}
              className="bg-chip text-chip-ink aria-pressed:bg-chip-on aria-pressed:text-chip-on-ink mt-2 min-h-11 rounded-[3px] px-[15px] text-[15px] leading-none focus-visible:-outline-offset-3"
            >
              {label}
            </button>
          ))}
        </div>
      </div>
    </>
  );
};
