"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import {
  fetchMe,
  login as loginRequest,
  logout as logoutRequest,
} from "@/lib/partner";
import {
  clearTokens,
  sessionSnapshot,
  subscribeToSession,
  type Tokens,
} from "../lib/partner-session";
import type { User } from "@/lib/types";

export type AuthStatus = "loading" | "authenticated" | "anonymous";

interface AuthContextValue {
  status: AuthStatus;
  user: User | null;
  signIn: (phone: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  reloadUser: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

const serverSnapshot = (): Tokens | null => null;

interface ResolvedUser {
  /** The access token this result belongs to. */
  token: string;
  user: User | null;
  failed: boolean;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const tokens = useSyncExternalStore(
    subscribeToSession,
    sessionSnapshot,
    serverSnapshot,
  );
  const [nonce, setNonce] = useState(0);
  const [resolved, setResolved] = useState<ResolvedUser | null>(null);

  const accessToken = tokens?.accessToken ?? null;

  // Only the async continuations write state, so the effect never queues a
  // cascading render; status below is derived from the token and the result.
  useEffect(() => {
    if (!accessToken) return;
    let active = true;
    fetchMe()
      .then((next) => {
        if (!active) return;
        setResolved({ token: accessToken, user: next, failed: false });
      })
      .catch(() => {
        if (!active) return;
        clearTokens();
        setResolved({ token: accessToken, user: null, failed: true });
      });
    return () => {
      active = false;
    };
  }, [accessToken, nonce]);

  const current =
    accessToken !== null && resolved?.token === accessToken ? resolved : null;

  const status: AuthStatus =
    accessToken === null
      ? "anonymous"
      : current === null
        ? "loading"
        : current.failed
          ? "anonymous"
          : "authenticated";

  const user = current?.failed ? null : (current?.user ?? null);

  const signIn = useCallback(async (phone: string, password: string) => {
    await loginRequest({ phone, password });
  }, []);

  const signOut = useCallback(async () => {
    await logoutRequest();
    clearTokens();
    setResolved(null);
  }, []);

  const reloadUser = useCallback(() => setNonce((value) => value + 1), []);

  const value = useMemo<AuthContextValue>(
    () => ({ status, user, signIn, signOut, reloadUser }),
    [status, user, signIn, signOut, reloadUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used within an AuthProvider");
  return value;
}
