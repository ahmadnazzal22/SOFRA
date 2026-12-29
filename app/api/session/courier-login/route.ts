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
    typeof body.username !== "string" ||
    typeof body.password !== "string" ||
    !body.username.trim()
  ) {
    return Response.json(
      { detail: "Phone number or username and password are required." },
      { status: 422 }
    );
  }

  let result;
  try {
    result = await callBackend("/auth/courier/login", {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({ username: body.username.trim(), password: body.password }),
    });
  } catch (error) {
    if (error instanceof BackendUnavailableError) return serviceUnavailable();
    throw error;
  }

  if (!result.ok) {
    return backendFailure(result);
  }
  if (!isRecord(result.payload)) {
    return Response.json(
      { detail: "Invalid response from the service." },
      { status: 502 }
    );
  }

  const payload = result.payload;
  if (
    typeof payload.access_token !== "string" ||
    typeof payload.refresh_token !== "string"
  ) {
    return Response.json(
      { detail: "Invalid response from the service." },
      { status: 502 }
    );
  }

  const cookieStore = await cookies();
  cookieStore.set(ACCESS_COOKIE, payload.access_token, sessionCookieOptions(ACCESS_MAX_AGE));
  cookieStore.set(REFRESH_COOKIE, payload.refresh_token, sessionCookieOptions(REFRESH_MAX_AGE));
  return Response.json({
    authenticated: true,
    requires_password_change: Boolean(payload.requires_password_change),
  });
}
