import type { Metadata } from "next";
import AdminConsole from "./admin-console";

export const metadata: Metadata = {
  title: "سُفرة | إدارة المطاعم",
  description: "إدارة علامات وفروع وقوائم سفرة.",
};

export default function ManagePage() {
  return <AdminConsole />;
}
