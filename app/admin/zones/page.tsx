import type { Metadata } from "next";
import AdminConsole from "@/app/manage/admin-console";

export const metadata: Metadata = {
  title: "المناطق | لوحة الإدارة – سُفرة",
  description: "إدارة المناطق والتوصيل من لوحة الإدارة.",
};

/**
 * إدارة المناطق. وحدة الإدارة الموحدة تشمل أقسام الفروع וסקירת البيانات
 * المصدرية التي تغطي مناطق التوصيل والفروع.
 */
export default function AdminZonesPage() {
  return <AdminConsole />;
}
