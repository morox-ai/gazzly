import type { ReactNode } from 'react';
import type { Edition } from '../lib/api';
import { fullDay } from '../lib/dates';
import { Masthead } from './masthead';
import { OwnSites } from './own-sites';
import { StoryItem } from './story-item';

type EditionViewProps = {
  edition: Edition;
  ending: string;
  children: ReactNode;
};

export const EditionView = ({ edition, ending, children }: EditionViewProps) => {
  const [lead, ...rest] = edition.stories;
  const hasSites = edition.sites.length > 0;
  const day = fullDay(edition.date);

  return (
    <>
      <title>{`${day} — Gazzly`}</title>
      <header className="on-cover">
        <div className="frame flex min-h-[min(100svh,940px)] flex-col pt-[clamp(16px,2vw,28px)] pb-[clamp(20px,2.6vw,36px)] max-[760px]:min-h-[92svh]">
          <Masthead>
            <h1>{day}</h1>
          </Masthead>
          <div className="mt-auto pt-[clamp(48px,6vw,96px)]">
            {lead ? (
              <StoryItem story={lead} look="lead" />
            ) : (
              <>
                <p className="font-display text-lead font-extrabold text-balance">По твоим темам тихо</p>
                <p className="mt-[clamp(24px,3vw,44px)] max-w-[60ch] text-lg">
                  {hasSites
                    ? 'Подходящих новостей не нашлось. Ниже всё, что вышло на твоих сайтах.'
                    : 'Подходящих новостей не нашлось, и на твоих сайтах ничего нового.'}
                </p>
              </>
            )}
          </div>
        </div>
      </header>
      <main className="frame">
        {rest.length > 0 ? (
          <div className="grid-12 pt-[clamp(64px,8vw,120px)]">
            {rest.map((story) =>
              story.size === 'large' ? (
                <StoryItem
                  key={story.id}
                  story={story}
                  look="large"
                  className="col-span-10 col-start-1 my-[clamp(36px,4.4vw,68px)] first:mt-0 max-[760px]:col-span-full"
                />
              ) : (
                <StoryItem
                  key={story.id}
                  story={story}
                  look="text"
                  className="col-start-6 -col-end-1 my-[clamp(20px,2.2vw,30px)] first:mt-0 max-[760px]:col-start-1"
                />
              ),
            )}
          </div>
        ) : null}
        {hasSites ? <OwnSites sites={edition.sites} /> : null}
        <footer className="pt-[clamp(96px,12vw,180px)] pb-[clamp(48px,6vw,88px)]">
          <p className="font-display text-large font-bold">{ending}</p>
          <div className="text-soft mt-3 text-[17px]">{children}</div>
        </footer>
      </main>
    </>
  );
};
