import type { Metadata } from "next";
import AdminConsole from "@/app/manage/admin-console";

export const metadata: Metadata = {
  title: "المتاجر | لوحة الإدارة – سُفرة",
  description: "إدارة المتاجر والفروع والقوائم والأصناف وساعات العمل من لوحة الإدارة.",
};

/**
 * إدارة المتاجر. وحدة الإدارة الموحدة تشمل قسم العلامات والفروع
 * وقوائم الأصناف وساعات العمل ومراجعات البيانات المصدرية.
 */
export default function AdminStoresPage() {
  return <AdminConsole />;
}
