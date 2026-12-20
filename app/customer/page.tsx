"use client";

import { useEffect, useState } from "react";

const BACKEND_URL =
  typeof process !== "undefined" && process.env.NEXT_PUBLIC_BACKEND_URL
    ? process.env.NEXT_PUBLIC_BACKEND_URL
    : "http://127.0.0.1:8002";

export default function CustomerPage() {
  const [user, setUser] = useState<{ phone_e164: string; global_role: string | null } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const token = localStorage.getItem("sofra_access_token");
    if (!token) {
      setError("لا توجد جلسة نشطة. يرجى تسجيل الدخول.");
      setLoading(false);
      return;
    }
    fetch(`${BACKEND_URL}/auth/me`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((res) => {
        if (!res.ok) {
          localStorage.removeItem("sofra_access_token");
          localStorage.removeItem("sofra_refresh_token");
          window.location.href = "/signin";
          return;
        }
        return res.json();
      })
      .then((data) => {
        if (data) {
          setUser(data);
        }
      })
      .catch(() => {
        setError("تعذر تحميل بيانات المستخدم.");
      })
      .finally(() => {
        setLoading(false);
      });
  }, []);

  const handleLogout = () => {
    localStorage.removeItem("sofra_access_token");
    localStorage.removeItem("sofra_refresh_token");
    window.location.href = "/signin";
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-zinc-50 dark:bg-black">
        <div className="text-center">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600 mx-auto mb-4"></div>
          <p className="text-muted-foreground dark:text-zinc-400">جاري التحميل...</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-zinc-50 dark:bg-black">
        <div className="w-full max-w-md p-6 text-center">
          <h1 className="text-2xl font-bold text-foreground dark:text-white mb-2">خطأ</h1>
          <p className="text-red-600 dark:text-red-400">{error}</p>
          <button
            onClick={() => (window.location.href = "/signin")}
            className="mt-6 rounded-lg bg-blue-600 dark:bg-blue-600 px-4 py-3 text-white font-medium hover:bg-blue-700 dark:hover:bg-blue-700"
          >
            الانتقال إلى تسجيل الدخول
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-zinc-50 dark:bg-black">
      <nav className="bg-white dark:bg-zinc-900 border-b border-zinc-200 dark:border-zinc-800">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex justify-between h-16 items-center">
            <div className="flex items-center gap-2">
              <span className="text-xl font-bold text-foreground dark:text-white">سُفرة</span>
              <span className="text-sm text-muted-foreground dark:text-zinc-400">لوحة العميل</span>
            </div>
            <div className="flex items-center gap-4">
              <span className="text-sm text-foreground dark:text-white">
                {user?.global_role || "عميل"} ({user?.phone_e164})
              </span>
              <button
                onClick={handleLogout}
                className="text-sm text-red-600 dark:text-red-400 hover:underline font-medium"
              >
                تسجيل الخروج
              </button>
            </div>
          </div>
        </div>
      </nav>

      <main className="max-w-2xl mx-auto py-8 px-4 sm:px-6 lg:px-8">
        <div className="bg-white dark:bg-zinc-900 rounded-lg shadow border border-zinc-200 dark:border-zinc-800 p-6">
          <h1 className="text-2xl font-bold text-foreground dark:text-white mb-6">مرحباً بك في سُفرة</h1>

          <div className="grid gap-4 md:grid-cols-2">
            <div className="bg-zinc-100 dark:bg-zinc-800 rounded-lg p-4">
              <h2 className="text-sm font-medium text-muted-foreground dark:text-zinc-400 uppercase tracking-wider mb-2">رقم الهاتف</h2>
              <p className="text-lg font-medium text-foreground dark:text-white">{user?.phone_e164}</p>
            </div>
            <div className="bg-zinc-100 dark:bg-zinc-800 rounded-lg p-4">
              <h2 className="text-sm font-medium text-muted-foreground dark:text-zinc-400 uppercase tracking-wider mb-2">الحالة</h2>
              <p className="text-lg font-medium text-green-600 dark:text-green-400">نشط</p>
            </div>
          </div>

          <div className="mt-8">
            <h2 className="text-lg font-bold text-foreground dark:text-white mb-4">إجراءات الحساب</h2>
            <div className="space-y-3">
              <button
                onClick={() => (window.location.href = "/forgot-password")}
                className="w-full rounded-lg border border-zinc-300 dark:border-zinc-700 bg-white dark:bg-zinc-900 px-4 py-3 text-foreground dark:text-white hover:bg-zinc-200 dark:hover:bg-zinc-800 transition-colors"
              >
                إعادة تعيين كلمة المرور
              </button>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
