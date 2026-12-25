"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

/**
 * Mandatory first-login password change.
 *
 * Reached when the BFF login reports ``requires_password_change``. The form
 * posts to the same-origin BFF, which holds the session cookie and clears it
 * after the backend revokes all sessions.
 */
export default function ChangePasswordPage() {
  const router = useRouter();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    if (newPassword !== confirmPassword) {
      setError("كلمتا المرور الجديدتان غير متطابقتين.");
      return;
    }
    setBusy(true);
    try {
      const response = await fetch("/api/session/change-password", {
        method: "POST",
        headers: { "content-type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      if (!response.ok) {
        const data = (await response.json().catch(() => ({}))) as {
          detail?: unknown;
        };
        setError(
          typeof data.detail === "string"
            ? data.detail
            : "تعذر تغيير كلمة المرور.",
        );
        return;
      }
      router.replace("/signin");
    } catch {
      setError("تعذر الاتصال بالخدمة.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main
      dir="rtl"
      className="min-h-screen bg-cream-50 flex items-center justify-center px-6"
    >
      <form
        onSubmit={onSubmit}
        className="w-full max-w-md rounded-2xl border border-line bg-white p-8 shadow-soft space-y-5"
      >
        <div>
          <p className="text-xs font-medium uppercase tracking-wider text-ink-muted">
            SOFRA
          </p>
          <h1 className="mt-2 text-2xl font-bold text-ink">
            تغيير كلمة المرور
          </h1>
          <p className="mt-2 text-sm text-ink-soft">
            يجب تغيير كلمة المرور قبل متابعة استخدام الحساب.
          </p>
        </div>

        {error && (
          <div
            role="alert"
            className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700"
          >
            {error}
          </div>
        )}

        <label className="block text-sm font-medium text-ink">
          كلمة المرور الحالية
          <input
            type="password"
            autoComplete="current-password"
            value={currentPassword}
            onChange={(event) => setCurrentPassword(event.target.value)}
            required
            className="mt-2 w-full rounded-xl border border-line bg-white px-4 py-3 text-ink focus:border-forest-600 focus:outline-none focus:ring-2 focus:ring-forest-200"
          />
        </label>

        <label className="block text-sm font-medium text-ink">
          كلمة المرور الجديدة
          <input
            type="password"
            autoComplete="new-password"
            minLength={12}
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
            required
            className="mt-2 w-full rounded-xl border border-line bg-white px-4 py-3 text-ink focus:border-forest-600 focus:outline-none focus:ring-2 focus:ring-forest-200"
          />
        </label>

        <label className="block text-sm font-medium text-ink">
          تأكيد كلمة المرور الجديدة
          <input
            type="password"
            autoComplete="new-password"
            minLength={12}
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
            required
            className="mt-2 w-full rounded-xl border border-line bg-white px-4 py-3 text-ink focus:border-forest-600 focus:outline-none focus:ring-2 focus:ring-forest-200"
          />
        </label>

        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-xl bg-forest-700 px-6 py-4 font-bold text-white transition hover:bg-forest-800 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {busy ? "جارٍ الحفظ…" : "حفظ كلمة المرور"}
        </button>
      </form>
    </main>
  );
}
