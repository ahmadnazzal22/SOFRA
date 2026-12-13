import type { Metadata } from "next";
import { SignInView } from "@/app/components/auth/signin-view";

export const metadata: Metadata = {
  title: "أكمل حسابك",
  description: "أكمل حساب سُفرة المرتبط بحساب Google الذي تحقّقت منه.",
};

/**
 * Completion step for a verified Google identity that has no SOFRA account yet.
 *
 * A static route, not a query-driven branch: the form is identical for every
 * visitor, the Google link ticket lives in an HttpOnly cookie, and the account
 * still has to pass phone verification before any session can exist.
 */
export default function GoogleCompletePage() {
  return (
    <SignInView
      googleEnabled={Boolean(process.env.GOOGLE_CLIENT_ID)}
      googleStatus="link_required"
    />
  );
}
