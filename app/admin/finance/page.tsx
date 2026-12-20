import type { Metadata } from "next";
import FinanceCommandCenter from "@/app/manage/finance/finance-command-center";

export const metadata: Metadata = {
  title: "سُفرة | المركز المالي",
  description: "مراقبة الدفاتر والمدفوعات والتسويات والتقارير المالية.",
};

export default function AdminFinancePage() {
  return <FinanceCommandCenter />;
}
