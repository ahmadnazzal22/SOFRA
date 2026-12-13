"use client";

import { useLocale } from "@/app/lib/locale";

/**
 * First focusable element on the page: keyboard users can jump the header
 * straight to the page's `<main>`. Styling lives in globals.css (.skip-link).
 */
export function SkipLink({ target = "main" }: { target?: string }) {
  const { t } = useLocale();
  return (
    <a className="skip-link" href={`#${target}`}>
      {t("skip.content")}
    </a>
  );
}
