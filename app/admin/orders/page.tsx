import type { Metadata } from "next";
import AdminConsole from "@/app/manage/admin-console";

export const metadata: Metadata = {
  title: "الطلبات | لوحة الإدارة – سُفرة",
  description: "عرض الطلبات وتحديث حالاتها ومتابعتها من لوحة الإدارة.",
};

/**
 * إدارة الطلبات. وحدة الإدارة الموحدة تشمل قسم الطلبات الذي يغطي
 * عرض الطلبات، البحث، التصفية، وتحديث الحالات.
 */
export default function AdminOrdersPage() {
  return <AdminConsole />;
}
