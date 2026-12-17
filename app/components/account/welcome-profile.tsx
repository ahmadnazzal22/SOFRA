"use client";

import { Sparkles, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { updateMyProfile } from "@/app/lib/account";
import type { CustomerUser } from "@/app/lib/types";
import type { Locale } from "@/app/lib/locale";
import { Button } from "@/app/components/ui/button";
import "./account.css";

const TEXT = {
  ar: {
    eyebrow: "خطوة واحدة قبل ما نبدأ",
    title: "أهلاً بك في سُفرة",
    body: "كيف تحب نناديك؟ اسمك هو اللي يظهر في حسابك، وبيه يرحّب فيك المساعد.",
    label: "الاسم الكامل",
    placeholder: "مثال: أحمد العلي",
    required: "الاسم الكامل مطلوب للمتابعة.",
    save: "حفظ ومتابعة",
    saving: "جارٍ الحفظ…",
    error: "تعذّر حفظ الاسم. جرّب مرة أخرى.",
    logout: "تسجيل الخروج",
    privacy: "الاسم يُحفظ في حسابك فقط، وما يظهر لأي مطعم.",
    phone: "رقم الهاتف",
    email: "البريد الإلكتروني",
    notRegistered: "غير مسجّل",
  },
  en: {
    eyebrow: "One step before we start",
    title: "Welcome to SOFRA",
    body: "What should we call you? Your name shows on your account, and the assistant greets you with it.",
    label: "Full name",
    placeholder: "e.g. Ahmad Ali",
    required: "A full name is required to continue.",
    save: "Save and continue",
    saving: "Saving…",
    error: "Couldn't save the name. Try again.",
    logout: "Sign out",
    privacy: "The name stays on your account and is never shown to a restaurant.",
    phone: "Phone number",
    email: "Email",
    notRegistered: "Not registered",
  },
} as const;

const MAX_NAME = 120;

/**
 * First-entry gate: shown only while the signed-in account has no saved name
 * (or the backend still reports the profile as incomplete). It writes through
 * the real account endpoint and disappears once the profile is complete.
 */
export function WelcomeProfile({
  user,
  locale,
  onSaved,
  onLogout,
}: {
  user: CustomerUser;
  locale: Locale;
  onSaved: (updated: CustomerUser) => void | Promise<void>;
  onLogout: () => void;
}) {
  const text = TEXT[locale];
  const [name, setName] = useState(user.full_name?.trim() ?? "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [closed, setClosed] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const sheetRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    sheetRef.current?.focus();
    inputRef.current?.focus();
  }, []);

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy) return;
    const value = name.trim();
    if (!value) {
      setError(text.required);
      inputRef.current?.focus();
      return;
    }
    setBusy(true);
    setError("");
    try {
      const updated = await updateMyProfile(value);
      // Close immediately so the backdrop cannot intercept later clicks.
      // Session refresh runs in the background to update the shell state.
      setClosed(true);
      void onSaved(updated);
    } catch {
      setError(text.error);
    } finally {
      setBusy(false);
    }
  };

  if (closed) return null;
  // Do not re-render if the account is already complete (e.g. after session
  // refresh updated the user but this component is still mounted).
  if (user.full_name?.trim() && user.profile_completed) return null;

  return (
    <div className="acct-backdrop" role="presentation" style={{ pointerEvents: "none" }}>
      <div
        className="acct-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby="welcome-profile-title"
        ref={sheetRef}
        tabIndex={-1}
      >
        <div className="acct-sheetHead">
          <div>
            <p className="acct-sheetEyebrow">
              <Sparkles size={12} aria-hidden="true" /> {text.eyebrow}
            </p>
            <h2 id="welcome-profile-title" className="acct-sheetTitle">
              {text.title}
            </h2>
          </div>
        </div>
        <p className="acct-sheetBody">{text.body}</p>

        <form className="acct-form" onSubmit={submit} noValidate>
          <label className="acct-label" htmlFor="welcome-profile-name">
            {text.label}
            <input
              id="welcome-profile-name"
              ref={inputRef}
              className="acct-input"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder={text.placeholder}
              maxLength={MAX_NAME}
              autoComplete="name"
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? "welcome-profile-error" : undefined}
              required
            />
          </label>
          {error ? (
            <p id="welcome-profile-error" className="acct-message acct-messageError" role="alert">
              {error}
            </p>
          ) : null}
          <div className="acct-actions">
            <Button type="submit" loading={busy}>
              {busy ? text.saving : text.save}
            </Button>
            <button type="button" className="acct-logout" onClick={onLogout}>
              <X size={13} aria-hidden="true" /> {text.logout}
            </button>
          </div>
        </form>
        <div className="acct-form" aria-label={text.phone}>
          <div className="acct-readonly"><span>{text.phone}</span><span className="acct-readonlyValue" dir="ltr">{user.phone_e164 ?? text.notRegistered}</span></div>
          <div className="acct-readonly"><span>{text.email}</span><span className="acct-readonlyValue" dir="auto">{user.email ?? text.notRegistered}</span></div>
        </div>
        <p className="acct-fine">{text.privacy}</p>
      </div>
    </div>
  );
}
