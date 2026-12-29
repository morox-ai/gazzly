'use client';

import { type FormEvent, useEffect, useRef, useState } from 'react';
import type { Profile, Story } from '../lib/api';
import { interestsProblem, MAX_INTERESTS } from '../lib/interests';
import { send } from '../lib/send';
import { Button } from './button';
import { Cover } from './cover';
import { Masthead } from './masthead';
import { Status } from './status';
import { StoryItem } from './story-item';
import { settleReactions } from './use-reaction';
import { useRequest } from './use-request';

const DRAFT_KEY = 'interests';

const readDraft = (): string => {
  try {
    return sessionStorage.getItem(DRAFT_KEY) ?? '';
  } catch {
    return '';
  }
};

const writeDraft = (interests: string) => {
  try {
    if (interests) sessionStorage.setItem(DRAFT_KEY, interests);
    else sessionStorage.removeItem(DRAFT_KEY);
  } catch {
    return;
  }
};

export const Onboarding = ({ stories }: { stories: Story[] }) => {
  const [isRating, setIsRating] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { isBusy, message, setMessage, run } = useRequest();
  const hasStories = stories.length > 0;

  useEffect(() => {
    if (field.current && !field.current.value) field.current.value = readDraft();
  }, []);

  useEffect(() => {
    if (!isRating) return;
    window.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, [isRating]);

  const finish = () =>
    run<Profile>(
      async () => {
        if (!(await settleReactions())) return { status: 'failed', reason: 'unsaved_reaction' };
        return send('PUT', '/api/profile', { interests: field.current?.value ?? '' });
      },
      () => {
        writeDraft('');
        window.location.reload();
        return 'Готово, открываю страницу выпуска.';
      },
    );

  const proceed = (event: FormEvent) => {
    event.preventDefault();
    const problem = interestsProblem(field.current?.value ?? '');
    if (problem) {
      setMessage(problem);
      field.current?.focus();
      return;
    }
    setMessage('');
    if (hasStories) setIsRating(true);
    else void finish();
  };

  const goBack = () => {
    if (isBusy) return;
    setMessage('');
    setIsRating(false);
    requestAnimationFrame(() => field.current?.focus());
  };

  return (
    <>
      <div hidden={isRating}>
        <Cover headline="О чём тебе интересно читать?" isSignedIn>
          <form onSubmit={proceed} className="max-w-[900px]">
            <label htmlFor="interests" className="block max-w-[60ch] text-lg">
              Напиши пару фраз своими словами. Например: ракеты и космос, история шрифтов, шахматы, но без криминала.
            </label>
            <textarea
              ref={field}
              id="interests"
              rows={2}
              maxLength={MAX_INTERESTS}
              readOnly={isBusy}
              onChange={(event) => {
                writeDraft(event.target.value);
                setMessage('');
              }}
              className="field font-display field-sizing-content mt-4 min-h-[calc(2lh+28px)] px-4 py-3 text-[clamp(30px,3.6vw,48px)] leading-[1.05] font-bold"
            />
            <Button type="submit" isBusy={isBusy} className="mt-4">
              {hasStories ? 'Дальше' : 'Собрать первый выпуск'}
            </Button>
            <Status message={message} />
          </form>
        </Cover>
      </div>
      <div hidden={!isRating} className="frame pt-[clamp(16px,2vw,28px)] pb-[clamp(64px,8vw,120px)]">
        <header>
          <Masthead />
        </header>
        <main className="grid-12 pt-[clamp(56px,8vw,112px)] max-[760px]:block">
          <div className="sticky top-6 col-span-5 self-start max-[760px]:static max-[760px]:mb-12">
            <h1
              ref={heading}
              tabIndex={-1}
              className="font-display text-large font-extrabold text-balance outline-none"
            >
              Оцени несколько новостей
            </h1>
            <p className="mt-5 max-w-[34ch] text-lg">
              Так первый выпуск точнее попадёт в твой вкус. Отвечать на все необязательно.
            </p>
          </div>
          <div className="col-start-6 -col-end-1">
            <div inert={isBusy} className="space-y-[clamp(40px,4.4vw,60px)]">
              {stories.map((story) => (
                <StoryItem key={story.id} story={story} look="text" />
              ))}
            </div>
            <div className="mt-[clamp(56px,7vw,96px)] flex flex-wrap gap-2">
              <Button isBusy={isBusy} onClick={finish}>
                Собрать первый выпуск
              </Button>
              <Button look="quiet" isBusy={isBusy} onClick={goBack}>
                Вернуться к интересам
              </Button>
            </div>
            <Status message={message} />
          </div>
        </main>
      </div>
    </>
  );
};
