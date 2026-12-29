import type { Ref } from 'react';

export const Status = ({ message, ref }: { message: string; ref?: Ref<HTMLParagraphElement> }) => (
  <p ref={ref} role="status" tabIndex={-1} className="mt-4 max-w-[60ch] text-base outline-none empty:mt-0">
    {message}
  </p>
);
