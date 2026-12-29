import '../styles.css';

import type { ReactNode } from 'react';

export default async function RootLayout({ children }: { children: ReactNode }) {
  return <>{children}</>;
}

export const getConfig = async () => ({ render: 'static' }) as const;
