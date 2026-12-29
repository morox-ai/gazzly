'use client';

import { useEffect, useRef } from 'react';

export const TimezoneField = () => {
  const field = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (field.current) {
      field.current.value = Intl.DateTimeFormat().resolvedOptions().timeZone;
    }
  }, []);

  return <input ref={field} type="hidden" name="timezone" defaultValue="" />;
};
