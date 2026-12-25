/**
 * Exact courier paths the web console may relay through the BFF.
 *
 * This is a security allow-list, not a convenience list: the console relay
 * forwards the caller's session to the backend, so every additional path is an
 * additional capability. Keep it in sync with `app/lib/courier.ts` only.
 */

const UUID =
  "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}";

const COURIER_PATH_PATTERNS: readonly RegExp[] = [
  /^courier\/offers$/,
  new RegExp(`^courier/offers/${UUID}/(accept|reject)$`),
  /^courier\/deliveries$/,
  /^courier\/wallet$/,
];

export function isCourierPathAllowed(path: string): boolean {
  return COURIER_PATH_PATTERNS.some((pattern) => pattern.test(path));
}
