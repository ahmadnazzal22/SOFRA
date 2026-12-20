import type { Metadata } from "next";

import FinanceCommandCenter from "./finance-command-center";

export const metadata: Metadata = {
  title: "سُفرة | المركز المالي",
  description: "مراقبة الدفاتر والمدفوعات والتسويات والتقارير المالية.",
};

export default function FinancePage() {
  return <FinanceCommandCenter />;
}
