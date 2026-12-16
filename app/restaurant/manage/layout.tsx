import type { Metadata } from "next";
import { Noto_Kufi_Arabic, Noto_Sans_Arabic } from "next/font/google";
import type { ReactNode } from "react";

import { AppProviders } from "@/components/providers";
import "./partner.css";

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
  title: "لوحة المطعم | SOFRA Partner",
  description:
    "لوحة تحكم المطعم: الفروع والقوائم والطلبات والموظفون والإعدادات.",
};

/**
 * The partner dashboard was a standalone app mounted at the root; here it
 * lives under /restaurant/manage inside the customer application. The
 * providers, fonts and scoped stylesheet reproduce its original shell
 * without restyling the customer surfaces that share this document.
 */
export default function RestaurantManageLayout({ children }: { children: ReactNode }) {
  return (
    <div className={`partner-scope ${bodyFont.variable} ${displayFont.variable}`}>
      <AppProviders>{children}</AppProviders>
    </div>
  );
}
