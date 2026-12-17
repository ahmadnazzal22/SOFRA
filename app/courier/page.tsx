import { redirect } from "next/navigation";

export default function CourierPage() {
  redirect("/courier/");
}

export const metadata = {
  title: "سُفرة | مندوب التوصيل",
  description: "لوحة مندوب التوصيل — العروض، التوصيلات، المحفظة.",
};

export async function generateStaticParams() {
  return [{}];
}
