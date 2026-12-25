import { cookies } from "next/headers";

import { isSameOriginRequest } from "@/app/lib/origin";
import {
  ACCESS_COOKIE,
  REFRESH_COOKIE,
  sessionCookieOptions,
} from "@/app/lib/session-cookies";
import {
  BackendUnavailableError,
  backendFailure,
  callBackend,
  invalidJsonBody,
  invalidOrigin,
  isRecord,
  serviceUnavailable,
  validationFailure,
} from "@/app/lib/upstream";

/**
 * First-login password change (M-22).
 *
 * The backend blocks every other endpoint while ``password_change_required``
 * is set, so this is the only recovery path. The access cookie is forwarded
 * server-side; the browser never sees a token. On success the backend revokes
 * every session (M-02), so both cookies are cleared and the user signs in again.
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
    typeof body.current_password !== "string" ||
    typeof body.new_password !== "string"
  ) {
    return validationFailure("Current and new password are required.");
  }
  if (body.new_password.length < 12) {
    return validationFailure("The new password must be at least 12 characters.");
  }

  const cookieStore = await cookies();
  const access = cookieStore.get(ACCESS_COOKIE)?.value;
  if (!access) {
    return Response.json({ detail: "Authentication required." }, { status: 401 });
  }

  let result;
  try {
    result = await callBackend("/auth/change-password", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        accept: "application/json",
        authorization: `Bearer ${access}`,
      },
      body: JSON.stringify({
        current_password: body.current_password,
        new_password: body.new_password,
      }),
    });
  } catch (error) {
    if (error instanceof BackendUnavailableError) return serviceUnavailable();
    throw error;
  }

  if (!result.ok) {
    return backendFailure(result);
  }

  const cleared = sessionCookieOptions(0);
  cookieStore.set(ACCESS_COOKIE, "", cleared);
  cookieStore.set(REFRESH_COOKIE, "", cleared);
  return Response.json({ password_changed: true });
}
