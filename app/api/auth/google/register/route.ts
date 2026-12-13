import { cookies } from "next/headers";
import { isSameOriginRequest } from "@/app/lib/origin";
import { GOOGLE_LINK_COOKIE } from "@/app/lib/google-oauth-cookies";
import {
  BackendUnavailableError,
  backendFailure,
  callBackend,
  invalidJsonBody,
  invalidOrigin,
  isRecord,
  serviceUnavailable,
} from "@/app/lib/upstream";

/**
 * Complete a Google sign-up: create the phone account behind the verified
 * Google identity and send its verification code.
 *
 * The link ticket is read from its HttpOnly cookie, never from the request body,
 * so a page script cannot redeclare which Google account is being linked. The
 * account still starts `pending` and still needs its OTP, exactly like the
 * phone-only path.
 */
export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) {
    return invalidOrigin();
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return invalidJsonBody();
  }
  if (
    !isRecord(body) ||
    typeof body.phone !== "string" ||
    typeof body.password !== "string"
  ) {
    return Response.json(
      { detail: "Phone number and password are required." },
      { status: 422 },
    );
  }

  const store = await cookies();
  const linkTicket = store.get(GOOGLE_LINK_COOKIE)?.value ?? "";
  if (!linkTicket) {
    return Response.json(
      { detail: "Start the Google sign-in again." },
      { status: 409 },
    );
  }

  let result;
  try {
    result = await callBackend("/auth/google/register", {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({
        link_ticket: linkTicket,
        phone: body.phone,
        password: body.password,
      }),
    });
  } catch (error) {
    if (error instanceof BackendUnavailableError) return serviceUnavailable();
    throw error;
  }

  if (!result.ok) {
    return backendFailure(result);
  }
  store.delete(GOOGLE_LINK_COOKIE);
  return Response.json({ registered: true }, { status: 202 });
}
