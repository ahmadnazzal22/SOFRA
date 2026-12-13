"use client";

import { BadgeCheck, ChefHat, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Mascot, type MascotMood } from "@/app/components/conversation/mascot";
import {
  KitchenScene,
  type SceneOrder,
  type ScenePhase,
} from "@/app/components/conversation/kitchen-scene";
import type { CustomerOrderStatus } from "@/app/lib/types";
import "./preview.css";

const MOODS: Array<{ mood: MascotMood; label: string }> = [
  { mood: "idle", label: "جاهز" },
  { mood: "listening", label: "يستمع" },
  { mood: "thinking", label: "يفكّر" },
  { mood: "carrying", label: "يحمل الفاتورة" },
  { mood: "happy", label: "سعيد" },
  { mood: "sorry", label: "يعتذر" },
];

const PHASES: Array<{ status: CustomerOrderStatus; phase: ScenePhase; label: string }> = [
  { status: "pending", phase: "waiting", label: "بانتظار المطعم" },
  { status: "preparing", phase: "cooking", label: "قيد التحضير" },
  { status: "ready", phase: "plated", label: "جاهز" },
  { status: "out_for_delivery", phase: "delivering", label: "في الطريق" },
  { status: "delivered", phase: "delivered", label: "تم التسليم" },
  { status: "cancelled", phase: "stopped", label: "ملغى" },
];

const DEMO_ORDER: SceneOrder = {
  id: "preview-order",
  status: "preparing",
  total: "",
  currency: "JOD",
  created_at: new Date().toISOString(),
  items: [
    { item_name: "طبق رئيسي", quantity: 1 },
    { item_name: "مقبلات", quantity: 1 },
    { item_name: "مشروب", quantity: 1 },
  ],
};

export default function DesignPreviewPage() {
  const [mood, setMood] = useState<MascotMood>("idle");
  const [status, setStatus] = useState<CustomerOrderStatus>("preparing");
  const [showScene, setShowScene] = useState(true);

  useEffect(() => {
    const stored = window.localStorage.getItem("sofra.locale") ?? "ar";
    const target = stored === "en" ? "en" : "ar";
    const dir = target === "ar" ? "rtl" : "ltr";
    document.documentElement.lang = target as "ar" | "en";
    document.documentElement.dir = dir;
  }, []);

  return (
    <div className="cnv-shell">
      <div className="cnv-preview">
        <header className="cnv-preview-head">
          <div>
            <p className="cnv-preview-kicker">
              معاينة تصميم — المرحلة 1
            </p>
            <h1 className="cnv-preview-title">سُفرة بوت-فرست</h1>
            <p className="cnv-preview-sub">
              الشاشة الرئيسية للبوت، شخصية المساعد، ومشهد المطبخ بعد تأكيد الطلب.
              معاينة وهمية: لا تنقل أي طلب، ولا تقرأ قوائم الفروع، ولا تتابع حالة
              حقيقية، ولا تُنشئ أمراً.
            </p>
          </div>
          <span className="cnv-preview-flag">
            <ShieldCheck size={14} aria-hidden="true" /> نموذج للاطلاع فقط، لا بيانات طلب حقيقية
          </span>
        </header>

        <section className="cnv-preview-controls" aria-label="التحكم في المعاينة">
          <div className="cnv-preview-group">
            <p className="cnv-preview-label">حالة الشخصية</p>
            <div className="cnv-preview-buttons">
              {MOODS.map((item) => (
                <button
                  key={item.mood}
                  type="button"
                  className={`cnv-preview-button ${mood === item.mood ? "is-active" : ""}`}
                  aria-pressed={mood === item.mood}
                  onClick={() => setMood(item.mood)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>

          <div className="cnv-preview-group">
            <p className="cnv-preview-label">
              <ChefHat size={14} aria-hidden="true" /> حالة الطلب في مشهد المطبخ
            </p>
            <div className="cnv-preview-buttons">
              {PHASES.map((item) => (
                <button
                  key={item.status}
                  type="button"
                  className={`cnv-preview-button ${status === item.status ? "is-active" : ""}`}
                  aria-pressed={status === item.status}
                  onClick={() => {
                    setStatus(item.status);
                    setShowScene(true);
                  }}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        </section>

        <div className="cnv-preview-body">
          <div className="cnv-preview-main">
            <p className="cnv-preview-note">
              معاينة المكوّنات فقط. الشاشة الكاملة بعد تسجيل الدخول تعرض نفس
              المكوّنات مع بيانات الفروع الحقيقية.
            </p>
            <Mascot mood={mood} />
          </div>

          <div className="cnv-preview-main">
            {showScene ? (
              <KitchenScene
                order={DEMO_ORDER}
                locale="ar"
                onDismiss={() => setShowScene(false)}
              />
            ) : (
              <button
                type="button"
                className="cnv-preview-reopen"
                onClick={() => setShowScene(true)}
              >
                إظهار مشهد المطبخ مرة أخرى
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
