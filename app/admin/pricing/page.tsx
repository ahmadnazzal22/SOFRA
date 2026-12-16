import type { Metadata } from "next";
import PricingConsole from "@/app/manage/pricing/pricing-console";

export const metadata: Metadata = {
  title: "سُفرة | العروض والتوصيل والولاء",
  description: "إدارة العروض وتسعير التوصيل وبرنامج الولاء.",
};

export default function AdminPricingPage() {
  return <PricingConsole />;
}
