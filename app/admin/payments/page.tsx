import type { Metadata } from "next";
import FinanceCommandCenter from "@/app/manage/finance/finance-command-center";

export const metadata: Metadata = {
  title: "المدفوعات | لوحة الإدارة – سُفرة",
  description: "عرض ومتابعة بيانات المدفوعات والاختبار فقط، دون تحصيل أو تسوية حقيقية.",
};

/**
 * المدفوعات. يُعرض عبر المركز المالي المرفق بالفعل في /manage/finance.
 */
export default function AdminPaymentsPage() {
  return <FinanceCommandCenter />;
}
