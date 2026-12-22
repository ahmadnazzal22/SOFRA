import type { Metadata } from "next";
import AdminConsole from "@/app/manage/admin-console";

export const metadata: Metadata = {
  title: "المستخدمون | لوحة الإدارة – سُفرة",
  description: "إدارة حسابات المستخدمين،كلمة المرور، والحالات من لوحة الإدارة.",
};

/**
 * إدارة المستخدمين. وحدة الإدارة الموحدة تشمل قسم المستخدمين الذي يغطي
 * إنشاء الحسابات (مطعم / مندوب / عميل)، إعادة تعيين كلمة المرور، وتغيير الحالات.
 */
export default function AdminUsersPage() {
  return <AdminConsole />;
}
