import type { Metadata } from "next";
import PricingConsole from "./pricing-console";

export const metadata: Metadata = {
  title: "سُفرة | العروض والتوصيل والولاء",
  description: "إدارة العروض وتسعير التوصيل وبرنامج الولاء.",
};

export default function PricingPage() {
  return <PricingConsole />;
}
