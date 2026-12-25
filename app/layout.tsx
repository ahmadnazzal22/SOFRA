import type { Metadata } from "next";
import { Noto_Kufi_Arabic, Noto_Sans_Arabic } from "next/font/google";

import { AppProviders } from "@/components/providers";
import { SkipLink } from "@/components/skip-link";
import "./globals.css";

const bodyFont = Noto_Sans_Arabic({
  variable: "--font-body",
  subsets: ["arabic", "latin"],
  display: "swap",
});

const displayFont = Noto_Kufi_Arabic({
  variable: "--font-display",
  subsets: ["arabic", "latin"],
  weight: ["500", "600", "700"],
  display: "swap",
});

export const metadata: Metadata = {
  title: "سُفرة — بوابة الشركاء | SOFRA Partner",
  description:
    "لوحة إدارة المطعم: الفروع والقوائم والموظفون. Restaurant dashboard for branches, menus and staff.",
};

/**
 * Applies the stored language before first paint so the document direction is
 * correct without a flash. Arabic (RTL) is the default.
 *
 * Because this script changes `lang`/`dir` before React hydrates, the `<html>`
 * element carries `suppressHydrationWarning`: the difference is intentional and
 * would otherwise be reported as a hydration error on every visit.
 */
const LOCALE_BOOTSTRAP = `(function(){try{var l=window.localStorage.getItem("sofra.partner.locale");if(l!=="ar"&&l!=="en")l="ar";document.documentElement.lang=l;document.documentElement.dir=l==="ar"?"rtl":"ltr";}catch(e){}})();`;

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="ar"
      dir="rtl"
      className={`${bodyFont.variable} ${displayFont.variable}`}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: LOCALE_BOOTSTRAP }} />
      </head>
      <body>
        <AppProviders>
          <SkipLink />
          {children}
        </AppProviders>
      </body>
    </html>
  );
}
