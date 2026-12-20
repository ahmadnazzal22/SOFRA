import { cookies } from "next/headers";
import { isSameOriginRequest } from "@/app/lib/origin";
import {
  ACCESS_COOKIE,
  ACCESS_MAX_AGE,
  REFRESH_COOKIE,
  REFRESH_MAX_AGE,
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
    typeof body.challenge_token !== "string" ||
    typeof body.code !== "string"
  ) {
    return validationFailure("Challenge and verification code are required.");
  }

  let result;
  try {
    result = await callBackend("/auth/mfa/verify", {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({
        challenge_token: body.challenge_token,
        code: body.code,
      }),
    });
  } catch (error) {
    if (error instanceof BackendUnavailableError) return serviceUnavailable();
    throw error;
  }

  if (!result.ok) {
    return backendFailure(result);
  }
  const payload = result.payload;
  if (
    !isRecord(payload) ||
    typeof payload.access_token !== "string" ||
    typeof payload.refresh_token !== "string"
  ) {
    return Response.json(
      { detail: "Invalid response from the service." },
      { status: 502 },
    );
  }

  const cookieStore = await cookies();
  cookieStore.set(ACCESS_COOKIE, payload.access_token, sessionCookieOptions(ACCESS_MAX_AGE));
  cookieStore.set(REFRESH_COOKIE, payload.refresh_token, sessionCookieOptions(REFRESH_MAX_AGE));
  return Response.json({ authenticated: true });
}
