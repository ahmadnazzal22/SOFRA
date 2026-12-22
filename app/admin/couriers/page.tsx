import type { Metadata } from "next";
import AdminConsole from "@/app/manage/admin-console";

export const metadata: Metadata = {
  title: "المندوبون | لوحة الإدارة – سُفرة",
  description: "إدارة ملفات المناديب والتوافر والملفات الشخصية من لوحة الإدارة.",
};

/**
 * إدارة المناديب. وحدة الإدارة الموحدة تشمل قسم المستخدمين الذي يغطي
 * إنشاء حسابات المناديب، rôlesهم، وحساباتهم المرتبطة.
 */
export default function AdminCouriersPage() {
  return <AdminConsole />;
}
