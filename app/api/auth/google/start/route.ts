import { createHash, randomBytes } from "node:crypto";
import { cookies } from "next/headers";
import {
  GOOGLE_NEXT_COOKIE,
  GOOGLE_NONCE_COOKIE,
  GOOGLE_STATE_COOKIE,
  GOOGLE_VERIFIER_COOKIE,
  handshakeCookieOptions,
  safeNextPath,
} from "@/app/lib/google-oauth-cookies";
import {
  BackendUnavailableError,
  callBackend,
  isRecord,
} from "@/app/lib/upstream";

/**
 * Begin "Sign in with Google".
 *
 * The backend stays the single source of truth for whether Google is
 * configured, and it alone holds the client secret. This handler generates the
 * per-attempt secrets (state, nonce, PKCE verifier), keeps them in HttpOnly
 * cookies and redirects. Nothing about the user is decided here.
 */

function base64url(value: Buffer): string {
  return value.toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** Fixed, non-secret outcome label for the frontend log. */
function report(outcome: string, detail: Record<string, string | boolean> = {}) {
  console.warn(JSON.stringify({ event: "google.start", outcome, ...detail }));
}

export async function GET(request: Request) {
  const origin = new URL(request.url).origin;
  const next = safeNextPath(new URL(request.url).searchParams.get("next"));

  let config: { clientId: string; redirectUri: string; scopes: string };
  try {
    const result = await callBackend("/auth/google/config", {
      method: "GET",
      headers: { accept: "application/json" },
    });
    if (!result.ok || !isRecord(result.payload) || result.payload.enabled !== true) {
      report("unavailable", { reason: "backend_disabled", status: String(result.status) });
      return Response.redirect(`${origin}/signin?google=unavailable`, 302);
    }
    const clientId = result.payload.client_id;
    const redirectUri = result.payload.redirect_uri;
    if (typeof clientId !== "string" || typeof redirectUri !== "string" || !clientId) {
      report("unavailable", { reason: "invalid_config" });
      return Response.redirect(`${origin}/signin?google=config`, 302);
    }
    config = {
      clientId,
      redirectUri,
      scopes: typeof result.payload.scopes === "string" ? result.payload.scopes : "openid email profile",
    };
  } catch (error) {
    if (error instanceof BackendUnavailableError) {
      report("unavailable", { reason: "backend_unreachable" });
      return Response.redirect(`${origin}/signin?google=unavailable`, 302);
    }
    throw error;
  }

  if (process.env.GOOGLE_REDIRECT_URI && process.env.GOOGLE_REDIRECT_URI !== config.redirectUri) {
    // A mismatch would be rejected by Google and by the backend; fail clearly.
    report("unavailable", {
      reason: "redirect_uri_env_mismatch",
      envHost: new URL(process.env.GOOGLE_REDIRECT_URI).host,
      backendHost: new URL(config.redirectUri).host,
    });
    return Response.redirect(`${origin}/signin?google=redirect_mismatch`, 302);
  }

  // Cookies are scoped by host, not by port: starting the handshake on
  // 127.0.0.1 (or on another port) and letting Google return to the registered
  // localhost:3001 origin would lose state/nonce/verifier and fail the callback
  // with a misleading "cancelled". Always begin on the registered origin.
  //
  // The Host header, not request.url, is authoritative here: this Next.js
  // version normalizes request.url to an internal origin, so comparing it would
  // never detect the 127.0.0.1/localhost or port mismatch.
  const registered = new URL(config.redirectUri);
  const requestHost = (
    request.headers.get("host") || new URL(origin).host
  ).toLowerCase();
  if (requestHost !== registered.host.toLowerCase()) {
    const canonical = new URL("/api/auth/google/start", registered.origin);
    canonical.search = new URL(request.url).search;
    report("canonical_redirect", {
      requestHost,
      registeredHost: registered.host.toLowerCase(),
    });
    return Response.redirect(canonical.toString(), 302);
  }

  const state = base64url(randomBytes(32));
  const nonce = base64url(randomBytes(32));
  // 43–128 characters is the PKCE bound the backend enforces as well.
  const verifier = base64url(randomBytes(48));
  const challenge = base64url(createHash("sha256").update(verifier).digest());

  const store = await cookies();
  store.set(GOOGLE_STATE_COOKIE, state, handshakeCookieOptions());
  store.set(GOOGLE_NONCE_COOKIE, nonce, handshakeCookieOptions());
  store.set(GOOGLE_VERIFIER_COOKIE, verifier, handshakeCookieOptions());
  store.set(GOOGLE_NEXT_COOKIE, next, handshakeCookieOptions());

  const authorize = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  authorize.searchParams.set("client_id", config.clientId);
  authorize.searchParams.set("redirect_uri", config.redirectUri);
  authorize.searchParams.set("response_type", "code");
  authorize.searchParams.set("scope", config.scopes);
  authorize.searchParams.set("state", state);
  authorize.searchParams.set("nonce", nonce);
  authorize.searchParams.set("code_challenge", challenge);
  authorize.searchParams.set("code_challenge_method", "S256");
  authorize.searchParams.set("access_type", "online");
  authorize.searchParams.set("prompt", "select_account");

  return Response.redirect(authorize.href, 302);
}
