'use client';

import type { ReactNode } from 'react';

type SourceLinkProps = {
  id: number;
  url: string;
  children: ReactNode;
};

export const SourceLink = ({ id, url, children }: SourceLinkProps) => {
  const report = () => {
    navigator.sendBeacon(`/api/articles/${id}/click`);
  };

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      onClick={report}
      onAuxClick={(event) => {
        if (event.button === 1) report();
      }}
      className="py-2 underline-offset-3 hover:underline"
    >
      {children}
    </a>
  );
};
