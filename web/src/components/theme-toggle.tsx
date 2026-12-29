'use client';

import { THEME_KEY } from '../lib/theme';

const toggle = () => {
  const root = document.documentElement;
  const system = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  const next = (root.dataset.theme ?? system) === 'dark' ? 'light' : 'dark';
  const isSystem = next === system;
  if (isSystem) delete root.dataset.theme;
  else root.dataset.theme = next;
  try {
    if (isSystem) localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, next);
  } catch {
    return;
  }
};

export const ThemeToggle = () => (
  <button
    type="button"
    onClick={toggle}
    aria-label="Сменить тему"
    title="Сменить тему"
    className="-mr-[11px] grid size-11 place-items-center"
  >
    <svg viewBox="0 0 22 22" aria-hidden="true" className="size-[22px]">
      <circle cx="11" cy="11" r="8.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="M11 2.5a8.5 8.5 0 0 1 0 17z" fill="currentColor" />
    </svg>
  </button>
);
