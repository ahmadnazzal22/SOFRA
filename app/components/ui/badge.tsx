import type { ReactNode } from "react";
import "./ui.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("ui-");

export type BadgeTone = "open" | "closed" | "neutral" | "accent" | "ink";

const TONES: Record<BadgeTone, string> = {
  open: s.badgeOpen,
  closed: s.badgeClosed,
  neutral: s.badgeNeutral,
  accent: s.badgeAccent,
  ink: s.badgeInk,
};

export function Badge({
  tone = "neutral",
  dot,
  children,
  className,
}: {
  tone?: BadgeTone;
  dot?: boolean;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={[s.badge, TONES[tone], dot ? s.badgeDot : "", className]
        .filter(Boolean)
        .join(" ")}
    >
      {children}
    </span>
  );
}
