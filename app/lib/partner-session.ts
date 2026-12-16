/**
 * Client-side session storage for the partner dashboard.
 *
 * Tokens live in `localStorage` because the dashboard is a client-rendered SPA
 * (Cache Components makes server-side cookie reads a build error). The store is
 * module-level so every hook sees the same value and re-renders on change.
 */

export interface Tokens {
  accessToken: string;
  refreshToken: string;
  sessionId: string;
}

const ACCESS_KEY = "sofra.partner.access";
const REFRESH_KEY = "sofra.partner.refresh";
const SESSION_KEY = "sofra.partner.session";

let cache: Tokens | null | undefined;
const listeners = new Set<() => void>();

function isBrowser(): boolean {
  return typeof window !== "undefined";
}

export function getTokens(): Tokens | null {
  if (cache !== undefined) return cache;
  if (!isBrowser()) return null;
  try {
    const accessToken = window.localStorage.getItem(ACCESS_KEY);
    const refreshToken = window.localStorage.getItem(REFRESH_KEY);
    const sessionId = window.localStorage.getItem(SESSION_KEY);
    cache =
      accessToken && refreshToken && sessionId
        ? { accessToken, refreshToken, sessionId }
        : null;
  } catch {
    cache = null;
  }
  return cache;
}

export function setTokens(tokens: Tokens | null): void {
  cache = tokens;
  if (isBrowser()) {
    try {
      if (tokens) {
        window.localStorage.setItem(ACCESS_KEY, tokens.accessToken);
        window.localStorage.setItem(REFRESH_KEY, tokens.refreshToken);
        window.localStorage.setItem(SESSION_KEY, tokens.sessionId);
      } else {
        window.localStorage.removeItem(ACCESS_KEY);
        window.localStorage.removeItem(REFRESH_KEY);
        window.localStorage.removeItem(SESSION_KEY);
      }
    } catch {
      /* storage can be unavailable (private mode); the in-memory cache still works */
    }
  }
  for (const listener of listeners) listener();
}

export function clearTokens(): void {
  setTokens(null);
}

export function subscribeToSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Snapshot used by `useSyncExternalStore`. */
export function sessionSnapshot(): Tokens | null {
  return getTokens();
}
