"use client";

import Link from "next/link";
import { useState } from "react";

const BACKEND_URL =
  typeof process !== "undefined" && process.env.NEXT_PUBLIC_BACKEND_URL
    ? process.env.NEXT_PUBLIC_BACKEND_URL
    : "http://127.0.0.1:8002";

type Step = "phone" | "otp" | "success";

export default function ForgotPasswordPage() {
  const [step, setStep] = useState<Step>("phone");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [loading, setLoading] = useState(false);

  const clearMessages = () => {
    setError("");
    setInfo("");
  };

  const handleRequestOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    clearMessages();
    setLoading(true);
    try {
      const res = await fetch(`${BACKEND_URL}/auth/forgot-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone }),
      });
      if (res.status === 429) {
        setError("يرجى المحاولة مرة أخرى لاحقًا.");
        return;
      }
      if (!res.ok) {
        setError("تعذر إرسال رمز التحقق. يرجى المحاولة لاحقًا.");
        return;
      }
      const data = await res.json();
      if (data.detail) {
        setInfo(data.detail);
        setStep("otp");
      } else {
        setError("تعذر إرسال رمز التحقق. يرجى المحاولة لاحقًا.");
      }
    } catch {
      setError("تعذر الاتصال بالخادم. يرجى المحاولة لاحقًا.");
    } finally {
      setLoading(false);
    }
  };

  const handleResetPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    clearMessages();
    setLoading(true);
    if (newPassword !== confirmPassword) {
      setError("كلمة المرور وتأكيد كلمة المرور غير متطابقين.");
      setLoading(false);
      return;
    }
    if (newPassword.length < 12) {
      setError("يجب أن تتكون كلمة المرور من 12 رمزًا على الأقل.");
      setLoading(false);
      return;
    }
    try {
      const res = await fetch(`${BACKEND_URL}/auth/reset-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone, code, new_password: newPassword }),
      });
      if (res.status === 429) {
        setError("يرجى المحاولة مرة أخرى لاحقًا.");
        return;
      }
      if (!res.ok) {
        setError("فشل إعادة تعيين كلمة المرور. يرجى المحاولة لاحقًا.");
        return;
      }
      setStep("success");
    } catch {
      setError("تعذر الاتصال بالخادم. يرجى المحاولة لاحقًا.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      className="min-h-screen flex items-center justify-center bg-zinc-50 dark:bg-black"
      dir="rtl"
      lang="ar"
    >
      <div className="w-full max-w-md p-6">
        <div className="text-center mb-8">
          <h1 className="text-2xl font-bold text-foreground dark:text-white">
            {step === "success"
              ? "تم إعادة تعيين كلمة المرور"
              : step === "otp"
                ? "التحقق من الرمز"
                : "نسيت كلمة المرور؟"}
          </h1>
          <p className="text-muted-foreground dark:text-zinc-400 mt-2">
            {step === "success"
              ? "تم تحديث كلمة المرور بنجاح."
              : step === "otp"
                ? "أدخل الرمز الذي تم إرساله إلى هاتفك عبر واتساب."
                : "أدخل رقم هاتفك المسجل في سُفرة لاستعادة كلمة المرور."}
          </p>
        </div>

        {step === "phone" && (
          <form onSubmit={handleRequestOtp} className="space-y-4">
            <div className="space-y-2">
              <label className="block text-sm font-medium text-foreground dark:text-white">
                رقم الهاتف
              </label>
              <input
                id="phone"
                type="tel"
                autoComplete="tel"
                required
                className="w-full rounded-lg border border-zinc-300 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-4 py-3 text-foreground dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500 dark:focus:ring-blue-500 transition-colors"
                placeholder="+962 7X XXX XXXX"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
              <p className="text-xs text-muted-foreground dark:text-zinc-500">
                سيتم إرسال رمز التحقق عبر واتساب
              </p>
            </div>

            {info && (
              <div className="rounded-lg bg-blue-50 dark:bg-blue-900/20 p-4 text-blue-600 dark:text-blue-400 text-sm">
                {info}
              </div>
            )}

            {error && (
              <div className="rounded-lg bg-red-50 dark:bg-red-900/20 p-4 text-red-600 dark:text-red-400 text-sm">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full rounded-lg bg-blue-600 dark:bg-blue-600 px-4 py-3 text-white font-medium hover:bg-blue-700 dark:hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {loading ? "جاري الإرسال..." : "إرسال رمز التحقق"}
            </button>
          </form>
        )}

        {step === "otp" && (
          <form onSubmit={handleResetPassword} className="space-y-4">
            <div className="space-y-2">
              <label className="block text-sm font-medium text-foreground dark:text-white">
                رمز التحقق
              </label>
              <input
                id="code"
                type="text"
                autoComplete="one-time-code"
                inputMode="numeric"
                maxLength={6}
                required
                className="w-full rounded-lg border border-zinc-300 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-4 py-3 text-foreground dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500 dark:focus:ring-blue-500 transition-colors text-center tracking-widest"
                placeholder="000000"
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
              />
            </div>

            <div className="space-y-2">
              <label className="block text-sm font-medium text-foreground dark:text-white">
                كلمة المرور الجديدة
              </label>
              <input
                id="new-password"
                type="password"
                autoComplete="new-password"
                required
                minLength={12}
                className="w-full rounded-lg border border-zinc-300 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-4 py-3 text-foreground dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500 dark:focus:ring-blue-500 transition-colors"
                placeholder="أدخل كلمة مرور جديدة"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </div>

            <div className="space-y-2">
              <label className="block text-sm font-medium text-foreground dark:text-white">
                تأكيد كلمة المرور
              </label>
              <input
                id="confirm-password"
                type="password"
                autoComplete="new-password"
                required
                minLength={12}
                className="w-full rounded-lg border border-zinc-300 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-4 py-3 text-foreground dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500 dark:focus:ring-blue-500 transition-colors"
                placeholder="تأكيد كلمة المرور الجديدة"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
              />
            </div>

            {error && (
              <div className="rounded-lg bg-red-50 dark:bg-red-900/20 p-4 text-red-600 dark:text-red-400 text-sm">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full rounded-lg bg-blue-600 dark:bg-blue-600 px-4 py-3 text-white font-medium hover:bg-blue-700 dark:hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {loading ? "جاري إعادة التعيين..." : "إعادة تعيين كلمة المرور"}
            </button>
          </form>
        )}

        {step === "success" && (
          <div className="text-center py-8">
            <div className="w-16 h-16 rounded-full bg-green-100 dark:bg-green-900/30 flex items-center justify-center mx-auto mb-4">
              <svg className="w-8 h-8 text-green-600 dark:text-green-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
              </svg>
            </div>
            <h2 className="text-xl font-bold text-foreground dark:text-white">تم بنجاح</h2>
            <p className="text-muted-foreground dark:text-zinc-400 mt-2">
              تم إعادة تعيين كلمة المرور الخاصة بك بنجاح. تم إبطال جميع الجلسات السابقة لأسباب أمنية.
            </p>
            <Link
              href="/signin"
              className="mt-6 inline-block text-blue-600 dark:text-blue-400 hover:underline font-medium"
            >
              العودة إلى تسجيل الدخول
            </Link>
          </div>
        )}

        <div className="mt-6 text-center">
          <Link
            href="/signin"
            className="text-sm text-muted-foreground dark:text-zinc-400 hover:text-foreground dark:hover:text-white"
          >
            العودة إلى تسجيل الدخول
          </Link>
        </div>
      </div>
    </div>
  );
}
