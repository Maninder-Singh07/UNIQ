"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ProfileProvider } from "@/hooks/useProfile";

export function Providers({ children }: { children: React.ReactNode }) {
  // No pageview tracking: first-party aggregate funnel events only
  // (lib/analytics.ts). No third party, no cookie, no id.
  // Warm the backend on first load: the free Render tier sleeps after
  // ~15 min idle and takes ~1 min to wake. Pinging health (rate-limit
  // exempt) while the student reads/fills the profile hides most of
  // that wait; API timeouts are 90s, above the cold-start time.
  useEffect(() => {
    void fetch("/api/health", { cache: "no-store" }).catch(() => {});
  }, []);
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 60_000,
            retry: 2,
            refetchOnWindowFocus: false,
          },
        },
      })
  );
  return (
    <QueryClientProvider client={client}>
      <ProfileProvider>{children}</ProfileProvider>
    </QueryClientProvider>
  );
}
