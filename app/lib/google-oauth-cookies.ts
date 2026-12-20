/**
 * Cookie names and options for the Google OAuth handshake.
 *
 * The handshake values live server-side only: `state` binds the callback to the
 * browser that started it, `nonce` binds the id_token to this attempt, the PKCE
 * verifier protects the code exchange, and `next` carries the post-login
 * destination. None of them is readable by script.
 *
 * `sameSite: "lax"` (not the session default of `strict`) is required: Google
 * returns the browser through a cross-site top-level redirect, and a strict
 * cookie would be withheld, silently breaking every callback.
 */

export const GOOGLE_STATE_COOKIE = "sofra_goog_state";
export const GOOGLE_NONCE_COOKIE = "sofra_goog_nonce";
export const GOOGLE_VERIFIER_COOKIE = "sofra_goog_verifier";
export const GOOGLE_NEXT_COOKIE = "sofra_goog_next";
export const GOOGLE_LINK_COOKIE = "sofra_goog_link";

export const GOOGLE_HANDSHAKE_MAX_AGE = 600;

export function handshakeCookieOptions(maxAge: number = GOOGLE_HANDSHAKE_MAX_AGE) {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax" as const,
    path: "/",
    maxAge,
  };
}

/**
 * Only same-origin absolute paths are stored as a post-login destination:
 * `//host` and `https://host` would turn the callback into an open redirect.
 */
export function safeNextPath(value: string | null | undefined): string {
  if (!value || !value.startsWith("/") || value.startsWith("//")) return "/chat";
  try {
    const resolved = new URL(value, "http://sofra.local");
    if (resolved.pathname.startsWith("/signin")) return "/chat";
    if (resolved.pathname.startsWith("/api/auth/google")) return "/chat";
    if (resolved.pathname === "/") return "/chat";
    return `${resolved.pathname}${resolved.search}`;
  } catch {
    return "/chat";
  }
}
