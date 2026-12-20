"use client";

import { useI18n } from "./locale-provider";

/**
 * Keyboard bypass link rendered from the message catalog so its label follows
 * the active locale. Arabic-only text here would be announced in English.
 */
export function SkipLink() {
  const { t } = useI18n();

  return (
    <a className="skip-link" href="#main-content">
      {t("nav.skipToContent")}
    </a>
  );
}
