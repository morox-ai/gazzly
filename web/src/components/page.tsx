import type { ReactNode } from 'react';
import { Masthead, type SectionPath } from './masthead';

type PageProps = {
  title: string;
  current: SectionPath;
  children: ReactNode;
};

export const Page = ({ title, current, children }: PageProps) => (
  <div className="frame pt-[clamp(16px,2vw,28px)] pb-[clamp(64px,8vw,120px)]">
    <title>{`${title} — Gazzly`}</title>
    <header>
      <Masthead current={current} />
    </header>
    <main className="pt-[clamp(56px,8vw,112px)]">
      <h1 className="font-display text-lead font-extrabold">{title}</h1>
      {children}
    </main>
  </div>
);
