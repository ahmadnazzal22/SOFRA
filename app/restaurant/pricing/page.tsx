import type { Metadata } from "next";
import PricingConsole from "@/app/manage/pricing/pricing-console";

export const metadata: Metadata = {
  title: "سُفرة | عروض مطعمي وتوصيله",
  description: "إدارة عروض المطعم وتسعير توصيله وولاء زبائنه.",
};

export default function RestaurantPricingPage() {
  return <PricingConsole />;
}
