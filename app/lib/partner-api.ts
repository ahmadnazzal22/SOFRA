/**
 * Thin JSON client for the SOFRA Partner API.
 *
 * - Attaches the bearer access token from the session store.
 * - On a 401 it refreshes once (deduplicated across concurrent calls) and
 *   retries; if refresh fails the session is cleared so the UI can sign out.
 * - Normalises FastAPI error payloads into {@link ApiError}.
 */

import { clearTokens, getTokens, setTokens } from "./partner-session";
import type { TokenResponse } from "./types";

const BASE_URL = "/partner-api";

/**
 * Partner API calls are proxied same-origin via the Next.js rewrite
 * `/partner-api/:path* → ${backend}/:path*` (see next.config.ts). This keeps
 * the browser on the app origin so no cross-origin (CORS) preflight is
 * needed, which previously left the partner dashboard on empty/error screens
 * whenever `SOFRA_CORS_ORIGINS` was unset.
 */

export interface FieldIssue {
  field: string;
  message: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly issues: FieldIssue[];

  constructor(message: string, status: number, issues: FieldIssue[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.issues = issues;
  }

  /** True when the request never reached the server. */
  get isNetworkError(): boolean {
    return this.status === 0;
  }
}

export function apiBaseUrl(): string {
  return BASE_URL;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  auth?: boolean;
  signal?: AbortSignal;
}

let refreshInFlight: Promise<boolean> | null = null;

async function refreshTokens(): Promise<boolean> {
  const current = getTokens();
  if (!current) return false;
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    try {
      const response = await fetch(`${BASE_URL}/auth/refresh`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ refresh_token: current.refreshToken }),
      });
      if (!response.ok) return false;
      const tokens = (await response.json()) as TokenResponse;
      setTokens({
        accessToken: tokens.access_token,
        refreshToken: tokens.refresh_token,
        sessionId: tokens.session_id,
      });
      return true;
    } catch {
      return false;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

function normalizeIssues(detail: unknown): FieldIssue[] {
  if (!Array.isArray(detail)) return [];
  const issues: FieldIssue[] = [];
  for (const entry of detail) {
    if (typeof entry !== "object" || entry === null) continue;
    const record = entry as { loc?: unknown; msg?: unknown };
    const loc = Array.isArray(record.loc) ? record.loc : [];
    const field = [...loc]
      .reverse()
      .find((part): part is string => typeof part === "string" && part !== "body");
    issues.push({
      field: field ?? "_",
      message: typeof record.msg === "string" ? record.msg : "Invalid value.",
    });
  }
  return issues;
}

async function parseError(response: Response): Promise<ApiError> {
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    /* no body */
  }
  const detail =
    payload && typeof payload === "object" && "detail" in payload
      ? (payload as { detail: unknown }).detail
      : null;
  if (typeof detail === "string") {
    return new ApiError(detail, response.status);
  }
  if (Array.isArray(detail)) {
    const issues = normalizeIssues(detail);
    return new ApiError(issues[0]?.message ?? "Invalid request.", response.status, issues);
  }
  return new ApiError(response.statusText || "Request failed.", response.status);
}

async function send(
  path: string,
  options: RequestOptions,
  accessToken: string | null,
): Promise<Response> {
  const headers = new Headers();
  if (options.body !== undefined) headers.set("content-type", "application/json");
  if (accessToken) headers.set("authorization", `Bearer ${accessToken}`);
    return fetch(`${BASE_URL}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
    cache: "no-store",
  });
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const auth = options.auth ?? true;
  const tokens = auth ? getTokens() : null;

  let response: Response;
  try {
    response = await send(path, options, tokens?.accessToken ?? null);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("network", 0);
  }

  if (response.status === 401 && auth && tokens) {
    const refreshed = await refreshTokens();
    if (refreshed) {
      const next = getTokens();
      try {
        response = await send(path, options, next?.accessToken ?? null);
      } catch {
        throw new ApiError("network", 0);
      }
    } else {
      clearTokens();
    }
  }

  if (response.status === 204) return undefined as T;

  if (!response.ok) throw await parseError(response);

  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError("invalid-response", response.status);
  }
}
