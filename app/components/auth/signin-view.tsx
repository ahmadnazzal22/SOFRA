"use client";

import { ArrowLeft, ArrowRight, Languages, Loader2, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ApiError, requestJson } from "@/app/lib/api";
import { useLocale, setLocale } from "@/app/lib/locale";
import {
  isChallengeExpired,
  readMfaChallenge,
  secondsRemaining,
} from "@/app/lib/mfa-challenge";
import { Wordmark } from "@/app/components/brand/wordmark";
import { Mascot } from "@/app/components/conversation/mascot";
import { Button } from "@/app/components/ui/button";
import { SkipLink } from "@/app/components/ui/skip-link";
import "./signin.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("auth-");

/**
 * Set when the visitor leaves for Google, read when they come back. Google can
 * refuse *before* redirecting (unverified app, account not on the test-user
 * list, Workspace policy), in which case no server route runs at all; without
 * this marker the page would silently look unchanged and the failure would
 * have no visible trace anywhere.
 */
const GOOGLE_ATTEMPT_KEY = "sofra.google.attempt";
const GOOGLE_ATTEMPT_TTL_MS = 2 * 60 * 1000;

function readGoogleReason(value: string | null): string {
  if (!value) return "";
  return value.replace(/[^A-Za-z0-9_.-]/g, "").slice(0, 64);
}

type Mode = "login" | "register" | "verify" | "mfa" | "google";

type LoginResult = {
  authenticated?: boolean;
  requires_mfa?: true;
  challenge_token?: string;
  expires_in?: number;
};

export function SignInView({
  googleEnabled = false,
  googleStatus = "",
}: {
  googleEnabled?: boolean;
  /** Outcome code set by the Google callback; resolved during render. */
  googleStatus?: string;
}) {
  const router = useRouter();
  const { dir, t } = useLocale();
  const Forward = dir === "rtl" ? ArrowLeft : ArrowRight;
  const Backward = dir === "rtl" ? ArrowRight : ArrowLeft;
  const toggleLocale = useCallback(() => {
    const next = dir === "rtl" ? "en" : "ar";
    setLocale(next);
    document.documentElement.lang = next;
    document.documentElement.dir = next === "ar" ? "rtl" : "ltr";
  }, [dir]);
  /**
   * `next` is resolved on submit rather than through useSearchParams: that hook
   * forces this whole form out of the prerendered HTML (the page shipped an
   * empty shell and painted only after hydration, putting LCP at the mercy of
   * JS). The destination is only needed once sign-in succeeds anyway.
   *
   * Only same-origin absolute paths are followed: `//host` and `https://host`
   * would otherwise turn the sign-in redirect into an open redirect.
   */
  function destination(): string {
    const requested = new URLSearchParams(window.location.search).get("next") ?? "/";
    if (!requested.startsWith("/")) return "/";
    try {
      const resolved = new URL(requested, window.location.origin);
      if (resolved.origin !== window.location.origin) return "/";
      return resolved.pathname.startsWith("/signin")
        ? "/"
        : `${resolved.pathname}${resolved.search}`;
    } catch {
      return "/";
    }
  }

  const [mode, setMode] = useState<Mode>(
    googleStatus === "link_required" || googleStatus === "phone_required"
      ? "google"
      : "login",
  );
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState("");
  const [mfaExpiresAt, setMfaExpiresAt] = useState<number | null>(null);
  const [mfaSeconds, setMfaSeconds] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const googleErrorText = useCallback(
    (code: string): string => {
      if (!code || ["link_required", "phone_required", "linked"].includes(code)) return "";
      if (code === "cancelled") return t("auth.googleCancelled");
      if (code === "unavailable") return t("auth.googleUnavailable");
      if (code === "already_linked") return t("auth.googleAlreadyLinked");
      if (code === "expired") return t("auth.googleExpired");
      if (code === "config" || code === "redirect_mismatch") return t("auth.googleConfig");
      return t("auth.googleError");
    },
    [t],
  );
  const [error, setError] = useState(() => googleErrorText(googleStatus));
  const [googleReason, setGoogleReason] = useState("");
  const [notice, setNotice] = useState(
    googleStatus === "link_required"
      ? t("auth.googleLinkRequired")
      : googleStatus === "phone_required"
        ? t("auth.googlePhoneRequired")
        : googleStatus === "linked"
          ? t("auth.googleLinked")
          : "",
  );

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const g = params.get("google");

    // This component only renders after a completed handshake (`googleStatus`
    // prop) or when the callback sent an outcome, so any pending marker is
    // resolved and must not raise the "no reply" hint.
    if (g || googleStatus) {
      window.sessionStorage.removeItem(GOOGLE_ATTEMPT_KEY);
    }

    if (!g) {
      const startedAt = Number(window.sessionStorage.getItem(GOOGLE_ATTEMPT_KEY) ?? 0);
      if (!startedAt) return;
      window.sessionStorage.removeItem(GOOGLE_ATTEMPT_KEY);
      if (!Number.isFinite(startedAt) || Date.now() - startedAt > GOOGLE_ATTEMPT_TTL_MS) {
        return;
      }
      const hint = window.setTimeout(() => setError(t("auth.googleNoReturn")), 0);
      return () => window.clearTimeout(hint);
    }

    const timer = window.setTimeout(() => {
      if (g === "link_required" || g === "phone_required") {
        setMode("google");
        setNotice(
          g === "link_required" ? t("auth.googleLinkRequired") : t("auth.googlePhoneRequired"),
        );
        return;
      }
      if (g === "linked") {
        setNotice(t("auth.googleLinked"));
        return;
      }
      setGoogleReason(g === "error" ? readGoogleReason(params.get("reason")) : "");
      setError(googleErrorText(g));
    }, 0);
    return () => window.clearTimeout(timer);
  }, [googleErrorText, googleStatus, t]);

  useEffect(() => {
    if (mode !== "mfa" || mfaExpiresAt === null) return;
    const timer = window.setInterval(() => {
      const left = secondsRemaining(mfaExpiresAt);
      setMfaSeconds(left);
      if (left === 0) {
        setChallenge("");
        setError(t("auth.mfaExpired"));
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [mode, mfaExpiresAt, t]);

  function backToLogin() {
    setMode("login");
    setChallenge("");
    setMfaExpiresAt(null);
    setCode("");
    setPassword("");
    setError("");
    setNotice("");
  }

  const go = () => router.replace(destination());

  async function finishLogin() {
    const result = await requestJson<LoginResult>("/api/session/login", {
      method: "POST",
      body: JSON.stringify({ phone, password }),
    });
    const mfa = readMfaChallenge(result);
    if (mfa) {
      setChallenge(mfa.token);
      setMfaExpiresAt(mfa.expiresAt);
      setMfaSeconds(secondsRemaining(mfa.expiresAt));
      setCode("");
      setMode("mfa");
      setNotice(t("auth.mfaNotice"));
      return;
    }
    go();
  }

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");

    try {
      if (mode === "login") {
        await finishLogin();
      } else if (mode === "google") {
        // The verified Google link ticket rides in its HttpOnly cookie; only
        // the phone account is created here, and it still needs its OTP.
        await requestJson("/api/auth/google/register", {
          method: "POST",
          body: JSON.stringify({ phone, password }),
        });
        setMode("verify");
        setNotice(t("auth.registered"));
      } else if (mode === "register") {
        await requestJson("/api/auth/register", {
          method: "POST",
          body: JSON.stringify({ phone, password }),
        });
        setMode("verify");
        setNotice(t("auth.registered"));
      } else if (mode === "verify") {
        await requestJson("/api/auth/verify", {
          method: "POST",
          body: JSON.stringify({ phone, code }),
        });
        await finishLogin();
      } else if (mode === "mfa") {
        if (!challenge || isChallengeExpired(mfaExpiresAt)) {
          setError(t("auth.mfaExpired"));
          setChallenge("");
          return;
        }
        await requestJson("/api/session/mfa", {
          method: "POST",
          body: JSON.stringify({ challenge_token: challenge, code }),
        });
        go();
      }
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : caught instanceof Error
            ? caught.message
            : t("auth.busy"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function resendCode() {
    setBusy(true);
    setError("");
    try {
      await requestJson("/api/auth/resend", {
        method: "POST",
        body: JSON.stringify({ phone }),
      });
      setNotice(t("auth.resent"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("auth.busy"));
    } finally {
      setBusy(false);
    }
  }

  const isCodeStep = mode === "verify" || mode === "mfa";
  // The error is a validation result for the field(s) of the current step, so
  // it is announced with them rather than only rendered above the form.
  const errorId = error ? "auth-error" : undefined;

  return (
    <div className={s.page}>
      <SkipLink />
      <aside className={s.pitch}>
        <Wordmark href="/signin" />
        <div className={s.pitchBody}>
          {/* Marketing copy, not the page heading: the form title is the h1 so
              the page keeps one heading when this panel is hidden on phones. */}
          <p className={s.pitchTitle}>
            {t("auth.pitchTitle1")}
            <br />
            <span className={s.pitchAccent}>{t("auth.pitchTitle2")}</span>
          </p>
          <p className={s.pitchText}>{t("auth.pitchBody")}</p>
          <ul className={s.pitchList}>
            <li>{t("auth.point1")}</li>
            <li>{t("auth.point2")}</li>
            <li>{t("auth.point3")}</li>
          </ul>
        </div>
        <div className={s.pitchMascot} aria-hidden="true">
          <Mascot mood="happy" />
        </div>
        <p className={s.pitchFine}>{t("auth.finePitch")}</p>
      </aside>

      <main id="main" className={s.panel} tabIndex={-1}>
        <div className={s.panelTop}>
          <div className={s.mobileBrand}>
            <Wordmark href="/signin" />
          </div>
          <button
            type="button"
            className={s.langButton}
            onClick={toggleLocale}
            aria-label={`${t("lang.switch")} — ${t("lang.switchLabel")}`}
          >
            <Languages size={15} aria-hidden="true" />
            {t("lang.switch")}
          </button>
        </div>

        <div className={s.card}>
          <header className={s.cardHead}>
            <h1 className={s.cardTitle}>
              {mode === "login"
                ? t("auth.loginTitle")
                : mode === "register"
                  ? t("auth.registerTitle")
                  : mode === "verify"
                    ? t("auth.verifyTitle")
                    : mode === "mfa"
                      ? t("auth.mfaTitle")
                      : t("auth.googleCompleteTitle")}
            </h1>
            <p className={s.cardSub}>
              {mode === "login"
                ? t("auth.loginSub")
                : mode === "register"
                  ? t("auth.registerSub")
                  : mode === "verify"
                    ? t("auth.verifySub")
                    : mode === "mfa"
                      ? t("auth.mfaSub")
                      : t("auth.googleCompleteSub")}
            </p>
          </header>

          {notice ? <p className={s.notice}>{notice}</p> : null}
          {mode === "mfa" && mfaSeconds !== null ? (
            <p className={s.notice} aria-live="polite">
              {t("auth.mfaCountdown", { seconds: mfaSeconds })}
            </p>
          ) : null}
          {error ? (
            <p className={s.error} id={errorId} role="alert">
              {error}
              {googleReason ? (
                <span className={s.errorCode} dir="ltr">
                  {t("auth.googleReason", { code: googleReason })}
                </span>
              ) : null}
            </p>
          ) : null}

          <form className={s.form} onSubmit={onSubmit}>
            {!isCodeStep ? (
              <>
                <label className={s.field}>
                  <span className={s.label}>{t("auth.phone")}</span>
                  <input
                    className={s.input}
                    inputMode="tel"
                    autoComplete="tel"
                    placeholder="+962 7X XXX XXXX"
                    value={phone}
                    onChange={(event) => setPhone(event.target.value)}
                    required
                    dir="ltr"
                    aria-invalid={error ? true : undefined}
                    aria-describedby={errorId}
                  />
                </label>
                <label className={s.field}>
                  <span className={s.label}>{t("auth.password")}</span>
                  <input
                    className={s.input}
                    type="password"
                    autoComplete={mode === "register" ? "new-password" : "current-password"}
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    required
                    minLength={mode === "register" ? 12 : 1}
                    dir="ltr"
                    aria-invalid={error ? true : undefined}
                    aria-describedby={errorId}
                  />
                </label>
              </>
            ) : (
              <label className={s.field}>
                <span className={s.label}>{t("auth.code")}</span>
                <input
                  className={`${s.input} ${s.codeInput}`}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  value={code}
                  onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
                  required
                  dir="ltr"
                  aria-invalid={error ? true : undefined}
                  aria-describedby={errorId}
                />
              </label>
            )}

            <Button type="submit" block disabled={busy}>
              {busy ? <Loader2 size={16} className={s.spin} aria-hidden="true" /> : null}
              {mode === "login"
                ? t("auth.login")
                : mode === "register"
                  ? t("auth.register")
                  : t("auth.confirm")}
            </Button>
          </form>

          {googleEnabled && mode === "login" ? (
            <div className={s.social}>
              <a
                className={s.google}
                href="/api/auth/google/start"
                aria-label={t("auth.google")}
                onClick={() => {
                  try {
                    window.sessionStorage.setItem(GOOGLE_ATTEMPT_KEY, String(Date.now()));
                  } catch {
                    // Private mode / disabled storage: the hint is optional.
                  }
                }}
              >
                <svg className={s.googleIcon} viewBox="0 0 24 24" aria-hidden="true">
                  <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/>
                  <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/>
                  <path fill="#FBBC5E" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/>
                  <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/>
                </svg>
                <span>{t("auth.google")}</span>
              </a>
            </div>
          ) : null}

          <div className={s.actions}>
            {mode === "login" ? (
              <>
                <button
                  type="button"
                  className={s.linkButton}
                  onClick={() => {
                    setMode("register");
                    setError("");
                    setNotice("");
                  }}
                >
                  {t("auth.toRegister")}
                  <Forward size={14} aria-hidden="true" />
                </button>
                <a href="/forgot-password" className={s.forgotLink}>
                  {t("auth.forgotPassword")}
                </a>
                <button
                  type="button"
                  className={s.linkButton}
                  onClick={() => {
                    setMode("verify");
                    setError("");
                    setNotice("");
                  }}
                >
                  {t("auth.verifyFromLogin")}
                  <Forward size={14} aria-hidden="true" />
                </button>
              </>
            ) : null}
            {mode === "register" ? (
              <button
                type="button"
                className={s.linkButton}
                onClick={() => {
                  setMode("login");
                  setError("");
                  setNotice("");
                }}
              >
                <Backward size={14} aria-hidden="true" />
                {t("auth.toLogin")}
              </button>
            ) : null}
            {isCodeStep ? (
              <div className={s.codeActions}>
                {mode === "verify" ? (
                  <button
                    type="button"
                    className={s.linkButton}
                    onClick={() => void resendCode()}
                    disabled={busy}
                  >
                    {t("auth.resend")}
                  </button>
                ) : null}
                <button
                  type="button"
                  className={s.linkButton}
                  onClick={backToLogin}
                >
                  {t("auth.backToLogin")}
                </button>
              </div>
            ) : null}
          </div>

          <p className={s.fine}>
            <ShieldCheck size={14} aria-hidden="true" />
            {t("auth.fine")}
          </p>
        </div>
      </main>
    </div>
  );
}
