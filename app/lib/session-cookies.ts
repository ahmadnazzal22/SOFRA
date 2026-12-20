/**
 * Session cookie names and options shared by the BFF route handlers.
 *
 * Kept in one module so login, MFA and logout can never disagree about the
 * cookie name, lifetime, or flags.
 */

export const ACCESS_COOKIE = "sofra_access";
export const REFRESH_COOKIE = "sofra_refresh";
export const ACCESS_MAX_AGE = 120;
export const REFRESH_MAX_AGE = 60 * 60 * 24 * 30;

export function sessionCookieOptions(maxAge: number) {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax" as const,
    path: "/",
    maxAge,
  };
}
