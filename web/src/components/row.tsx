import type { ReactNode } from 'react';

export const Row = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="grid-12 mt-[clamp(40px,5vw,72px)] max-[760px]:block">
    <h2 className="font-display text-site sticky top-6 col-span-5 self-start font-bold wrap-break-word max-[760px]:static max-[760px]:mb-3">
      {title}
    </h2>
    <div className="col-start-6 -col-end-1 max-w-[60ch] text-lg">{children}</div>
  </section>
);
