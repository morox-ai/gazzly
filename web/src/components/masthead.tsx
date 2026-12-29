import type { ReactNode } from 'react';
import { ThemeToggle } from './theme-toggle';

const SECTIONS = [
  { href: '/archive', label: 'Архив' },
  { href: '/sources', label: 'Источники' },
  { href: '/settings', label: 'Настройки' },
] as const;

export type SectionPath = (typeof SECTIONS)[number]['href'];

type MastheadProps = {
  current?: SectionPath | undefined;
  children?: ReactNode;
};

export const Masthead = ({ current, children }: MastheadProps) => (
  <div className="flex flex-wrap items-center gap-x-5">
    <a
      href="/"
      className="font-display text-[clamp(34px,3.4vw,46px)] leading-none font-extrabold tracking-[-0.01em]"
    >
      Gazzly
    </a>
    <div className="min-w-0 flex-1 basis-0 text-base leading-tight">{children}</div>
    <nav aria-label="Разделы" className="max-[760px]:order-last max-[760px]:basis-full">
      <ul className="flex gap-x-5">
        {SECTIONS.map(({ href, label }) => (
          <li key={href}>
            <a
              href={href}
              aria-current={href === current ? 'page' : undefined}
              className="flex min-h-11 items-center text-base decoration-2 underline-offset-[6px] hover:underline aria-[current=page]:underline"
            >
              {label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
    <ThemeToggle />
  </div>
);
