import { timingSafeEqual } from "node:crypto";
import { cookies } from "next/headers";
import {
  GOOGLE_LINK_COOKIE,
  GOOGLE_NEXT_COOKIE,
  GOOGLE_NONCE_COOKIE,
  GOOGLE_STATE_COOKIE,
  GOOGLE_VERIFIER_COOKIE,
  handshakeCookieOptions,
  safeNextPath,
} from "@/app/lib/google-oauth-cookies";
import {
  ACCESS_COOKIE,
  ACCESS_MAX_AGE,
  REFRESH_COOKIE,
  REFRESH_MAX_AGE,
  sessionCookieOptions,
} from "@/app/lib/session-cookies";
import {
  BackendUnavailableError,
  callBackend,
  isRecord,
} from "@/app/lib/upstream";

/**
 * Finish "Sign in with Google".
 *
 * The browser never sees a token: the code is exchanged server-to-server with
 * the client secret, the backend verifies the id_token, and only then are the
 * normal session cookies set. `state` is compared to the HttpOnly cookie in
 * constant time; a mismatch, a provider error or an unlinked account never
 * produces a session.
 */

function sameValue(left: string, right: string): boolean {
  const a = Buffer.from(left, "utf8");
  const b = Buffer.from(right, "utf8");
  return a.length === b.length && timingSafeEqual(a, b);
}

/**
 * Google's `error` query value is a closed set of short identifiers (for
 * example `access_denied` or `admin_policy_enforced`). It is safe to echo, but
 * it is still reduced to a conservative alphabet and bounded so the sign-in
 * banner can never render attacker-influenced markup or an unbounded string.
 */
function safeReason(value: string): string {
  return value.replace(/[^A-Za-z0-9_.-]/g, "").slice(0, 64);
}

/**
 * Server-side diagnostic for a failed attempt. Deliberately contains no code,
 * token, secret, nonce or verifier value: only fixed outcome labels, booleans
 * and Google's public `error` identifier. This is what makes a return from
 * Google visible in the frontend log even when the backend is never called
 * (state mismatch, provider denial, expired handshake).
 */
function report(outcome: string, detail: Record<string, string | boolean> = {}) {
  console.warn(JSON.stringify({ event: "google.callback", outcome, ...detail }));
}

export async function GET(request: Request) {
  const origin = new URL(request.url).origin;
  const url = new URL(request.url);
  const store = await cookies();

  const state = url.searchParams.get("state") ?? "";
  const code = url.searchParams.get("code") ?? "";
  const providerError = url.searchParams.get("error") ?? "";
  const expectedState = store.get(GOOGLE_STATE_COOKIE)?.value ?? "";
  const nonce = store.get(GOOGLE_NONCE_COOKIE)?.value ?? "";
  const verifier = store.get(GOOGLE_VERIFIER_COOKIE)?.value ?? "";
  const next = safeNextPath(store.get(GOOGLE_NEXT_COOKIE)?.value);

  for (const name of [
    GOOGLE_STATE_COOKIE,
    GOOGLE_NONCE_COOKIE,
    GOOGLE_VERIFIER_COOKIE,
    GOOGLE_NEXT_COOKIE,
  ]) {
    store.delete(name);
  }

  const stateMatches = Boolean(state && expectedState && sameValue(state, expectedState));
  report("received", {
    hasCode: Boolean(code),
    hasState: Boolean(state),
    hasStateCookie: Boolean(expectedState),
    hasNonceCookie: Boolean(nonce),
    hasVerifierCookie: Boolean(verifier),
    providerError: safeReason(providerError),
    host: url.host,
  });

  // Order matters: the state is checked before anything Google sent is acted
  // on. A missing/mismatched state cookie is *not* the same event as a user
  // cancelling, and collapsing both into "cancelled" is what made the original
  // failure look like a Google problem: the user started on a host/port other
  // than the registered redirect origin, the cookies never came back, and no
  // backend call was made. The distinct outcome now says so.
  if (!stateMatches) {
    report("rejected", { reason: "state_mismatch", hasStateCookie: Boolean(expectedState) });
    return Response.redirect(`${origin}/signin?google=expired`, 302);
  }
  if (!nonce || !verifier) {
    report("rejected", { reason: "handshake_incomplete" });
    return Response.redirect(`${origin}/signin?google=expired`, 302);
  }
  if (providerError) {
    report("rejected", {
      reason: "provider_error",
      providerError: safeReason(providerError),
    });
    return providerError === "access_denied"
      ? Response.redirect(`${origin}/signin?google=cancelled`, 302)
      : Response.redirect(
          `${origin}/signin?google=error&reason=${encodeURIComponent(safeReason(providerError))}`,
          302,
        );
  }
  if (!code) {
    report("rejected", { reason: "missing_code" });
    return Response.redirect(`${origin}/signin?google=expired`, 302);
  }

  // The code exchange must present the exact URI Google saw. The env value is
  // authoritative; the origin-derived fallback keeps the flow working when the
  // deployment only configured it on the backend.
  const redirectUri =
    process.env.GOOGLE_REDIRECT_URI ||
    new URL("/api/auth/google/callback", origin).toString();
  let result;
  try {
    result = await callBackend("/auth/google/exchange", {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({
        code,
        code_verifier: verifier,
        redirect_uri: redirectUri,
        nonce,
        state,
      }),
      // The shared 10 s bound is right for ordinary BFF reads, but the exchange
      // is a server-to-server round trip to Google plus, on a cold process, a
      // JWKS fetch. A slow first verification would otherwise surface as
      // "unavailable" even though Google accepted the code.
      signal: AbortSignal.timeout(45_000),
    });
  } catch (error) {
    if (error instanceof BackendUnavailableError) {
      report("rejected", { reason: "backend_unavailable" });
      return Response.redirect(`${origin}/signin?google=unavailable`, 302);
    }
    throw error;
  }

  if (result.ok && isRecord(result.payload)) {
    const accessToken = result.payload.access_token;
    const refreshToken = result.payload.refresh_token;
    if (typeof accessToken === "string" && typeof refreshToken === "string") {
      store.set(ACCESS_COOKIE, accessToken, sessionCookieOptions(ACCESS_MAX_AGE));
      store.set(REFRESH_COOKIE, refreshToken, sessionCookieOptions(REFRESH_MAX_AGE));
      report("completed", { outcome: "signed_in" });
      return Response.redirect(`${origin}${next}`, 302);
    }
  }

  if (result.status === 409 && isRecord(result.payload)) {
    const detail = isRecord(result.payload) ? result.payload : {};
    if (typeof detail.link_ticket === "string" && detail.link_ticket) {
      // The Google identity is verified but no SOFRA account owns it. Hold the
      // ticket in an HttpOnly cookie for the phone-registration step only, and
      // send the browser to the static completion route (no URL-driven state).
      store.set(
        GOOGLE_LINK_COOKIE,
        detail.link_ticket,
        handshakeCookieOptions(600),
      );
      report("completed", { outcome: "link_required" });
      return Response.redirect(`${origin}/signin/complete`, 302);
    }
    report("rejected", { reason: "link_conflict", status: String(result.status) });
    return Response.redirect(`${origin}/signin?google=error`, 302);
  }
  if (result.status === 403) {
    // Verified Google account that still needs a phone-verified session, or an
    // administrator (who must sign in with a password and MFA).
    report("completed", { outcome: "phone_required" });
    return Response.redirect(`${origin}/signin/complete`, 302);
  }
  report("rejected", {
    reason: "exchange_failed",
    status: String(result.status),
    exchangeReason: safeReason(
      isRecord(result.payload) && typeof result.payload.reason === "string"
        ? result.payload.reason
        : isRecord(result.payload) && typeof result.payload.detail === "string"
          ? result.payload.detail
          : "",
    ),
  });
  return Response.redirect(`${origin}/signin?google=error`, 302);
}
