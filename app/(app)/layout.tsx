import type { ReactNode } from "react";
import { SkipLink } from "@/app/components/ui/skip-link";

/**
 * Customer shell: the conversation owns the page. There is no catalog/chatbot/
 * orders navigation here — those capabilities live inside the conversation.
 *
 * `#main` is the skip-link target, so it must stay on the landmark element and
 * be programmatically focusable.
 */
export default function CustomerLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <SkipLink />
      <main id="main" className="app-main" tabIndex={-1}>
        {children}
      </main>
    </>
  );
}
