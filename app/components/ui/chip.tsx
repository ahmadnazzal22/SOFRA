import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import "./ui.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("ui-");

type ChipBase = {
  children: ReactNode;
  active?: boolean;
  size?: "sm" | "md";
  className?: string;
};

function classes(base: ChipBase) {
  return [
    s.chip,
    base.size === "sm" ? s.chipSm : "",
    base.active ? s.chipActive : "",
    base.className ?? "",
  ]
    .filter(Boolean)
    .join(" ");
}

export function Chip({
  active,
  size,
  className,
  children,
  ...rest
}: ChipBase & Omit<ComponentProps<"button">, "className" | "children">) {
  return (
    <button
      type="button"
      className={classes({ children, active, size, className })}
      aria-pressed={active}
      {...rest}
    >
      {children}
    </button>
  );
}

export function ChipLink({
  active,
  size,
  className,
  children,
  ...rest
}: ChipBase & Omit<ComponentProps<typeof Link>, "className" | "children">) {
  return (
    <Link
      className={classes({ children, active, size, className })}
      aria-current={active ? "page" : undefined}
      {...rest}
    >
      {children}
    </Link>
  );
}
