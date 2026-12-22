import type { Metadata } from "next";
import AdminConsole from "@/app/manage/admin-console";

export const metadata: Metadata = {
  title: "الصلاحيات | لوحة الإدارة – سُفرة",
  description: "إدارة الصلاحيات وأدوار المتاجر والمستخدمين من لوحة الإدارة.",
};

/**
 * إدارة الصلاحيات. وحدة الإدارة الموحدة تشمل قسم الصلاحيات الذي يغطي
 * عرض الصلاحيات وتعيينها لأدوار المتاجر.
 */
export default function AdminPermissionsPage() {
  return <AdminConsole />;
}
