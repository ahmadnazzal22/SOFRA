import type { Metadata } from "next";
import { SignInView } from "@/app/components/auth/signin-view";

export const metadata: Metadata = {
  title: "تسجيل الدخول",
  description: "سجّل الدخول إلى سُفرة لمتابعة المحادثة وبناء طلبك.",
};

export default function SignInPage() {
  // The page stays static and hydrates without reading the URL (a runtime
  // `searchParams` read here produced a Suspense boundary React could not
  // finish, breaking hydration for the language toggle). Google outcomes that
  // need a different form are their own static route; see ./complete.
  return <SignInView googleEnabled={Boolean(process.env.GOOGLE_CLIENT_ID)} />;
}
