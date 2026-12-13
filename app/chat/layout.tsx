import type { ReactNode } from "react";
import { SkipLink } from "@/app/components/ui/skip-link";

/**
 * The conversation route lives outside the customer `(app)` group, so it
 * needs the same shell: a skip link and a single focusable `<main id="main">`
 * landmark. Without it the page had no main landmark and axe reported
 * landmark-one-main / region violations.
 */
export default function ChatLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <SkipLink />
      <main id="main" className="app-main" tabIndex={-1}>
        {children}
      </main>
    </>
  );
}
