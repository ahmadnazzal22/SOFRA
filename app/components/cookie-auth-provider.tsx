"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { ApiError, requestJson } from "@/app/lib/api";
import type { User } from "@/lib/types";

export type CookieAuthStatus = "loading" | "authenticated" | "anonymous";

interface CookieAuthValue {
  status: CookieAuthStatus;
  user: User | null;
  signIn: (phone: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  reloadUser: () => Promise<void>;
}

const CookieAuthContext = createContext<CookieAuthValue | null>(null);

async function fetchCookieUser(): Promise<User | null> {
  try {
    const resp = await fetch("/api/console/auth/me", { credentials: "include" });
    if (!resp.ok) return null;
    return (await resp.json()) as User;
  } catch {
    return null;
  }
}

/**
 * Cookie-backed session for the customer ordering surface.
 *
 * The customer journey authenticates through the BFF session cookie
 * (`/api/session/login`), the same mechanism the conversation route uses.
 * The partner dashboard's token-based provider reads localStorage and cannot
 * see that cookie, so the customer page needs a cookie-aware provider.
 */
export function CookieAuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [status, setStatus] = useState<CookieAuthStatus>("loading");
  const mounted = useRef(false);

  const reloadUser = useCallback(async () => {
    const next = await fetchCookieUser();
    if (!mounted.current) return;
    setUser(next);
    setStatus(next ? "authenticated" : "anonymous");
  }, []);

  useEffect(() => {
    mounted.current = true;
    void reloadUser();
    return () => {
      mounted.current = false;
    };
  }, [reloadUser]);

  const signIn = useCallback(async (phone: string, password: string) => {
    // Use the shared JSON client so a localized backend message (invalid
    // credentials, rate limit, lockout) reaches the form instead of a generic
    // English "Sign in failed".
    const result = await requestJson<{
      authenticated?: boolean;
      requires_mfa?: true;
    }>("/api/session/login", {
      method: "POST",
      credentials: "include",
      body: JSON.stringify({ phone, password }),
    });
    if (result.requires_mfa) {
      // Customer login keeps the server-side MFA challenge return path; the
      // password-only page cannot complete a second factor yet, so surface a
      // clear message instead of pretending the session is ready.
      throw new ApiError(
        "هذا الحساب يتطلب التحقق بخطوتين. أكمل الدخول من صفحة " +
          "تسجيل الدخول المدعومة بالتحقق الثنائي.",
        401,
      );
    }
    await reloadUser();
  }, [reloadUser]);

  const signOut = useCallback(async () => {
    try {
      await fetch("/api/session/logout", { method: "POST", credentials: "include" });
    } catch {
      // Best effort: clear local state regardless.
    }
    setUser(null);
    setStatus("anonymous");
  }, []);

  const value = useMemo<CookieAuthValue>(
    () => ({ status, user, signIn, signOut, reloadUser }),
    [status, user, signIn, signOut, reloadUser],
  );

  return <CookieAuthContext.Provider value={value}>{children}</CookieAuthContext.Provider>;
}

export function useCookieAuth(): CookieAuthValue {
  const value = useContext(CookieAuthContext);
  if (!value) throw new Error("useCookieAuth must be used within a CookieAuthProvider");
  return value;
}