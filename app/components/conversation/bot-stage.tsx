"use client";

import { ShoppingBag, Sparkles } from "lucide-react";
import type { Locale } from "@/app/lib/locale";
import type { Chip } from "@/app/lib/conversation";
import { Mascot, type MascotMood } from "./mascot";

/** Conversation states the rail card reflects. */
export type StageMood = MascotMood;

const MOOD_LABEL: Record<StageMood, { ar: string; en: string }> = {
  idle: { ar: "جاهز أسمعك", en: "Ready when you are" },
  listening: { ar: "أستمع إليك…", en: "Listening…" },
  thinking: { ar: "أفكّر وأبحث…", en: "Thinking…" },
  happy: { ar: "تمام، تم!", en: "All done!" },
  carrying: { ar: "أحمل لك الفاتورة", en: "Holding your bill" },
  sorry: { ar: "بعتذر، صار في مشكلة", en: "Sorry, something went wrong" },
};

export function BotStage({
  mood,
  locale,
  line,
  chips,
  onChip,
  cartCount,
  onCart,
}: {
  mood: StageMood;
  locale: Locale;
  line: string;
  chips?: Chip[];
  onChip: (chip: Chip) => void;
  cartCount: number;
  onCart: () => void;
}) {
  const ar = locale !== "en";
  const label = ar ? MOOD_LABEL[mood].ar : MOOD_LABEL[mood].en;

  return (
    <section className="cnv-stage" aria-label={ar ? "مساعد سُفرة" : "SOFRA assistant"}>
      <p className="cnv-stage-eyebrow">
        <Sparkles size={12} aria-hidden="true" />
        {ar ? "مساعد سُفرة" : "SOFRA assistant"}
      </p>

      <div className="cnv-stage-mascot">
        <Mascot mood={mood} />
      </div>

      <p className={`cnv-stage-status cnv-stage-status--${mood}`} aria-live="polite">
        <span className="cnv-stage-pulse" aria-hidden="true" />
        {label}
      </p>

      <p className="cnv-stage-line">{line}</p>

      <div className="cnv-stage-actions">
        {chips?.length ? (
          <div className="cnv-stage-chips">
            {chips.slice(0, 3).map((chip) => (
              <button
                key={chip.label}
                type="button"
                className="cnv-stage-chip"
                onClick={() => onChip(chip)}
              >
                {chip.label}
              </button>
            ))}
          </div>
        ) : null}

        <button type="button" className="cnv-stage-cart" onClick={onCart}>
          <ShoppingBag size={14} aria-hidden="true" />
          {cartCount > 0
            ? ar
              ? `${cartCount} في السلة — راجعها`
              : `${cartCount} in cart — review`
            : ar
              ? "السلة فاضية"
              : "Cart is empty"}
        </button>
      </div>

    </section>
  );
}
