"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError } from "@/lib/partner-api";
import { errorMessageKey } from "@/lib/errors";
import { useAuth } from "@/components/auth-provider";
import { LanguageSwitcher } from "@/components/language-switcher";
import { useI18n } from "@/components/locale-provider";
import { Alert, Button, Card, Field, Input, Spinner } from "@/components/ui";
import { Wordmark } from "@/components/wordmark";

export default function RestaurantLoginPage() {
  const { t } = useI18n();
  const { status, signIn } = useAuth();
  const router = useRouter();

  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<{ phone?: string; password?: string }>({});

  useEffect(() => {
    if (status === "authenticated") router.replace("/restaurant/manage");
  }, [status, router]);

  if (status === "loading" || status === "authenticated") {
    return (
      <div style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <Spinner large />
      </div>
    );
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    const nextErrors: { phone?: string; password?: string } = {};
    if (!phone.trim()) nextErrors.phone = t("auth.required");
    if (!password) nextErrors.password = t("auth.required");
    setFieldErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;

    setSubmitting(true);
    setError(null);
    try {
      await signIn(phone.trim(), password);
      router.replace("/restaurant/manage");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setError(t("error.unauthorized"));
      } else {
        setError(t(errorMessageKey(caught)));
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth">
      <aside className="auth-aside">
        <Wordmark />
        <div className="stack">
          <p className="eyebrow" style={{ color: "var(--accent-soft)" }}>
            {t("app.partner")}
          </p>
          <h1 style={{ color: "var(--ink-inverse)" }}>{t("auth.heroTitle")}</h1>
          <p style={{ maxWidth: "46ch", opacity: 0.85 }}>{t("auth.heroBody")}</p>
          <ul className="stack stack-sm" style={{ marginBlockStart: 8 }}>
            {(["auth.heroPoint1", "auth.heroPoint2", "auth.heroPoint3"] as const).map(
              (key) => (
                <li key={key} className="cluster" style={{ gap: 10, opacity: 0.9 }}>
                  <span
                    aria-hidden
                    style={{
                      width: 6,
                      height: 6,
                      borderRadius: "50%",
                      background: "var(--accent)",
                    }}
                  />
                  {t(key)}
                </li>
              ),
            )}
          </ul>
        </div>
        <p style={{ fontSize: "0.8rem", opacity: 0.6 }}>
          {t("app.name")} — {t("app.partner")}
        </p>
      </aside>

      <main className="auth-main">
        <div className="auth-card stack">
          <div className="cluster-between">
            <h2>{t("auth.title")}</h2>
            <LanguageSwitcher />
          </div>
          <p className="muted">{t("auth.subtitle")}</p>

          {error ? <Alert variant="error">{error}</Alert> : null}

          <Card className="card-flat">
            <form className="card-body stack" onSubmit={handleSubmit} noValidate>
              <Field
                label={t("auth.phone")}
                htmlFor="login-phone"
                required
                error={fieldErrors.phone}
              >
                <Input
                  id="login-phone"
                  name="phone"
                  type="tel"
                  autoComplete="username"
                  dir="ltr"
                  inputMode="tel"
                  placeholder={t("auth.phonePlaceholder")}
                  value={phone}
                  invalid={Boolean(fieldErrors.phone)}
                  onChange={(event) => setPhone(event.target.value)}
                />
              </Field>

              <Field
                label={t("auth.password")}
                htmlFor="login-password"
                required
                error={fieldErrors.password}
              >
                <Input
                  id="login-password"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  invalid={Boolean(fieldErrors.password)}
                  onChange={(event) => setPassword(event.target.value)}
                />
              </Field>

              <Button
                type="submit"
                variant="primary"
                size="lg"
                block
                loading={submitting}
              >
                {submitting ? t("auth.signingIn") : t("auth.signIn")}
              </Button>
            </form>
          </Card>
        </div>
      </main>
    </div>
  );
}