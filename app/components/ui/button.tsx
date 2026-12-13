import Link from "next/link";
import type { ComponentProps, ButtonHTMLAttributes } from "react";
import "./ui.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("ui-");

export type ButtonVariant =
  | "primary"
  | "secondary"
  | "ghost"
  | "quiet"
  | "danger";

const VARIANTS: Record<ButtonVariant, string> = {
  primary: s.btnPrimary,
  secondary: s.btnSecondary,
  ghost: s.btnGhost,
  quiet: s.btnQuiet,
  danger: s.btnDanger,
};

export function buttonClass(
  variant: ButtonVariant = "primary",
  options: { size?: "sm" | "md" | "lg"; block?: boolean } = {},
): string {
  const sizeClass =
    options.size === "sm" ? s.btnSm : options.size === "lg" ? s.btnLg : "";
  return [s.btn, VARIANTS[variant], sizeClass, options.block ? s.btnBlock : ""]
    .filter(Boolean)
    .join(" ");
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: "sm" | "md" | "lg";
  block?: boolean;
  loading?: boolean;
};

export function Button({
  variant = "primary",
  size = "md",
  block,
  loading,
  className,
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      className={[buttonClass(variant, { size, block }), className]
        .filter(Boolean)
        .join(" ")}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? <span className={s.spinner} aria-hidden="true" /> : null}
      {children}
    </button>
  );
}

type ButtonLinkProps = ComponentProps<typeof Link> & {
  variant?: ButtonVariant;
  size?: "sm" | "md" | "lg";
  block?: boolean;
};

export function ButtonLink({
  variant = "primary",
  size = "md",
  block,
  className,
  children,
  ...rest
}: ButtonLinkProps) {
  return (
    <Link
      className={[buttonClass(variant, { size, block }), className]
        .filter(Boolean)
        .join(" ")}
      {...rest}
    >
      {children}
    </Link>
  );
}
