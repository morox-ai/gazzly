import type { ReactNode } from 'react';
import { Masthead } from './masthead';

type CoverProps = {
  headline: string;
  isSignedIn?: boolean;
  children: ReactNode;
};

export const Cover = ({ headline, isSignedIn = false, children }: CoverProps) => (
  <main className="on-cover min-h-svh">
    <div className="frame flex min-h-svh flex-col pt-[clamp(16px,2vw,28px)] pb-[clamp(20px,2.6vw,36px)]">
      <header>
        {isSignedIn ? (
          <Masthead />
        ) : (
          <p className="font-display flex min-h-11 items-center text-[clamp(34px,3.4vw,46px)] leading-none font-extrabold tracking-[-0.01em]">
            Gazzly
          </p>
        )}
      </header>
      <h1 className="font-display text-lead mt-auto max-w-[12em] pt-16 font-extrabold text-balance">{headline}</h1>
      <div className="mt-[clamp(24px,3vw,44px)]">{children}</div>
    </div>
  </main>
);
