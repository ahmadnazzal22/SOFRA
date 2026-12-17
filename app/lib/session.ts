"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, requestJson } from "./api";
import type { CustomerUser } from "./types";

type LoginResult = {
  authenticated?: boolean;
  requires_mfa?: true;
  challenge_token?: string;
};

export function useSession() {
  const [user, setUser] = useState<CustomerUser | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    setBusy(true);
    try {
      const current = await requestJson<CustomerUser>("/api/console/auth/me");
      setUser(current);
      setError("");
      return current;
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setUser(null);
        setError("");
        return null;
      }
      setError(
        caught instanceof Error ? caught.message : "تعذّر التحقق من الجلسة.",
      );
      throw caught;
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void requestJson<CustomerUser>("/api/console/auth/me")
      .then((current) => {
        if (active) setUser(current);
      })
      .catch((caught: unknown) => {
        if (!active) return;
        if (!(caught instanceof ApiError && caught.status === 401)) {
          setError(
            caught instanceof Error ? caught.message : "تعذّر التحقق من الجلسة.",
          );
        }
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (phone: string, password: string) => {
    setBusy(true);
    setError("");
    try {
      const result = await requestJson<LoginResult>("/api/session/login", {
        method: "POST",
        body: JSON.stringify({ phone, password }),
      });
      if (!result.requires_mfa) {
        const current = await requestJson<CustomerUser>("/api/console/auth/me");
        setUser(current);
      }
      return result;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "تعذّر تسجيل الدخول.");
      return null;
    } finally {
      setBusy(false);
    }
  }, []);

  const completeMfa = useCallback(async (token: string, code: string) => {
    setBusy(true);
    setError("");
    try {
      await requestJson<LoginResult>("/api/session/mfa", {
        method: "POST",
        body: JSON.stringify({ challenge_token: token, code }),
      });
      const current = await requestJson<CustomerUser>("/api/console/auth/me");
      setUser(current);
      return true;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "تعذّر التحقق من الرمز.");
      return false;
    } finally {
      setBusy(false);
    }
  }, []);

  const logout = useCallback(async () => {
    setBusy(true);
    try {
      await requestJson<void>("/api/session/logout", { method: "POST" });
      setUser(null);
      setError("");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "تعذّر تسجيل الخروج.");
    } finally {
      setBusy(false);
    }
  }, []);

  return { user, busy, error, setError, refresh, login, completeMfa, logout };
}
