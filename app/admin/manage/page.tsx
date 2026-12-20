import type { Metadata } from "next";
import AdminConsole from "@/app/manage/admin-console";

export const metadata: Metadata = {
  title: "لوحة الإدارة | سُفرة",
  description: "لوحة إدارة سُفرة: المتاجر والطلبات والتوصيل والمالية والصلاحيات.",
};

/**
 * Canonical admin route. The console itself is the original
 * app/manage/admin-console.tsx, mounted here at /admin/manage and still
 * served at /manage for existing links.
 */
export default function AdminManagePage() {
  return <AdminConsole />;
}
