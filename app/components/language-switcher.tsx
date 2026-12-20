"use client";

import { useI18n } from "./locale-provider";
import { IconGlobe } from "./icons";

export function LanguageSwitcher() {
  const { locale, setLocale, t } = useI18n();

  return (
    <div className="tabs" role="group" aria-label={t("topbar.language")}>
      <button
        type="button"
        className="tab"
        aria-pressed={locale === "ar"}
        onClick={() => setLocale("ar")}
      >
        {t("topbar.arabic")}
      </button>
      <button
        type="button"
        className="tab"
        aria-pressed={locale === "en"}
        onClick={() => setLocale("en")}
      >
        {t("topbar.english")}
      </button>
    </div>
  );
}

export function LanguageToggle() {
  const { locale, toggleLocale, t } = useI18n();
  return (
    <button
      type="button"
      className="btn btn-ghost btn-sm"
      onClick={toggleLocale}
      aria-label={t("topbar.language")}
    >
      <IconGlobe size={16} />
      {locale === "ar" ? "EN" : "ع"}
    </button>
  );
}
