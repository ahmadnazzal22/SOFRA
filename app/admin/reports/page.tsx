import type { Metadata } from "next";
import AdminConsole from "@/app/manage/admin-console";

export const metadata: Metadata = {
  title: "التقارير | لوحة الإدارة – سُفرة",
  description: "التقارير والتحليلات الإدارية من لوحة الإدارة.",
};

/**
 * التقارير والتحليلات. وحدة الإدارة الموحدة تربط بالمركز المالي
 * الذي يغطي لوحات المؤشرات والبيانات المالية.
 */
export default function AdminReportsPage() {
  return <AdminConsole />;
}
