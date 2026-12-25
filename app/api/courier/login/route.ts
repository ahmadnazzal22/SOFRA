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

/**
 * Courier sign-in (H-05).
 *
 * The courier web console authenticates against the real courier endpoint and
 * receives HttpOnly cookies, exactly like the customer/admin BFF. No bearer
 * token ever reaches browser JavaScript.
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
    typeof body.username !== "string" ||
    typeof body.password !== "string"
  ) {
    return Response.json(
      { detail: "Username and password are required." },
      { status: 422 },
    );
  }

  let result;
  try {
    result = await callBackend("/auth/courier/login", {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({
        username: body.username,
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
  if (!isRecord(result.payload)) {
    return Response.json(
      { detail: "Invalid response from the service." },
      { status: 502 },
    );
  }

  const payload = result.payload;
  if (payload.requires_mfa === true && typeof payload.challenge_token === "string") {
    return Response.json({
      requires_mfa: true,
      challenge_token: payload.challenge_token,
      expires_in: payload.expires_in,
    });
  }
  if (
    typeof payload.access_token !== "string" ||
    typeof payload.refresh_token !== "string"
  ) {
    return Response.json(
      { detail: "Invalid response from the service." },
      { status: 502 },
    );
  }

  const headers = new Headers({ "content-type": "application/json" });
  const accessOpts = sessionCookieOptions(ACCESS_MAX_AGE);
  const refreshOpts = sessionCookieOptions(REFRESH_MAX_AGE);
  headers.append(
    "Set-Cookie",
    `${ACCESS_COOKIE}=${payload.access_token}; Path=${accessOpts.path}; Max-Age=${accessOpts.maxAge}; SameSite=${accessOpts.sameSite}; HttpOnly${accessOpts.secure ? "; Secure" : ""}`,
  );
  headers.append(
    "Set-Cookie",
    `${REFRESH_COOKIE}=${payload.refresh_token}; Path=${refreshOpts.path}; Max-Age=${refreshOpts.maxAge}; SameSite=${refreshOpts.sameSite}; HttpOnly${refreshOpts.secure ? "; Secure" : ""}`,
  );
  return new Response(JSON.stringify({ authenticated: true }), {
    status: 200,
    headers,
  });
}
