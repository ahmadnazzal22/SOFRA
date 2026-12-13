/**
 * Shared MFA challenge parsing for the customer sign-in page and the partner
 * console. The backend returns `expires_in` in seconds; both UIs must show the
 * same deadline and stop accepting a code once it has passed.
 */

export const MFA_VERIFICATION_FAILED = "MFA verification failed.";
export const MFA_TEMPORARILY_UNAVAILABLE =
  "MFA verification is temporarily unavailable.";
export const ADMIN_MFA_REQUIRED = "Administrative MFA is required.";
export const ADMIN_MFA_NOT_CONFIGURED = "Administrative MFA is not configured.";

export type MfaChallenge = {
  token: string;
  /** Epoch milliseconds. `null` means the backend did not supply a TTL. */
  expiresAt: number | null;
};

/** Read a `/api/session/login` result without inventing a deadline. */
export function readMfaChallenge(payload: unknown): MfaChallenge | null {
  if (typeof payload !== "object" || payload === null) return null;
  const value = payload as Record<string, unknown>;
  if (value.requires_mfa !== true || typeof value.challenge_token !== "string") {
    return null;
  }
  const seconds = value.expires_in;
  const expiresAt =
    typeof seconds === "number" && Number.isFinite(seconds) && seconds > 0
      ? Date.now() + seconds * 1000
      : null;
  return { token: value.challenge_token, expiresAt };
}

/** Whole seconds left, never negative. `null` means the TTL is unknown. */
export function secondsRemaining(
  expiresAt: number | null,
  now: number = Date.now(),
): number | null {
  if (expiresAt === null) return null;
  return Math.max(0, Math.ceil((expiresAt - now) / 1000));
}

export function isChallengeExpired(
  expiresAt: number | null,
  now: number = Date.now(),
): boolean {
  const remaining = secondsRemaining(expiresAt, now);
  return remaining !== null && remaining === 0;
}
