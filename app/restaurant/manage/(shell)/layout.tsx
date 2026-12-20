import { Suspense, type ReactNode } from "react";

import { AppProviders } from "@/components/providers";
import { AppShell } from "@/components/app-shell";
import { Spinner } from "@/components/ui";

/**
 * The dashboard is an authenticated, client-rendered area: the shell reads
 * `usePathname()` and every page reads the signed-in account from the browser.
 * There is no useful instant shell to validate, so this segment opts out of
 * Cache Components' instant-navigation validation (the documented fix). It
 * must be a Server Component — `instant` throws in a Client Component.
 */
export const instant = false;

export default function DashboardLayout({ children }: { children: ReactNode }) {
  return (
    <AppProviders>
      <Suspense
        fallback={
          <div
            aria-busy="true"
            style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}
          >
            <Spinner large />
          </div>
        }
      >
        <AppShell>{children}</AppShell>
      </Suspense>
    </AppProviders>
  );
}
