import type { Metadata, Viewport } from "next";
import { Alexandria, IBM_Plex_Sans_Arabic } from "next/font/google";
import "./globals.css";
import "./components/design-system.css";

const display = Alexandria({
  subsets: ["arabic", "latin"],
  weight: ["500", "600", "700"],
  variable: "--font-display",
  display: "swap",
});

const body = IBM_Plex_Sans_Arabic({
  subsets: ["arabic", "latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-body",
  display: "swap",
});

export const metadata: Metadata = {
  title: {
    default: "سُفرة | اكتشف مطاعم الزرقاء واطلب من قوائمها الحقيقية",
    template: "%s · سُفرة",
  },
  description:
    "سُفرة تجمع قوائم المطاعم المنشورة في مكان واحد: اكتشف، قارن، واسأل مساعد سُفرة بلغتك.",
  applicationName: "سُفرة",
};

export const viewport: Viewport = {
  themeColor: "#0B0F12",
  colorScheme: "dark",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html
      lang="ar"
      dir="rtl"
      className={`${display.variable} ${body.variable}`}
    >
      <body>{children}</body>
    </html>
  );
}
