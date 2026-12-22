"use client";

import {
  useEffect,
  useId,
  useRef,
  useSyncExternalStore,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { createPortal } from "react-dom";

const noopSubscribe = () => () => {};

import { errorMessageKey } from "@/lib/errors";
import type { MessageKey } from "@/lib/i18n";
import { useI18n } from "./locale-provider";
import { IconAlert, IconInfo, IconLock } from "./icons";

/* ------------------------------------------------------------------ button */

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: "sm" | "md" | "lg";
  block?: boolean;
  loading?: boolean;
}

export function Button({
  variant = "secondary",
  size = "md",
  block,
  loading,
  className = "",
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  const classes = [
    "btn",
    `btn-${variant}`,
    size !== "md" ? `btn-${size}` : "",
    block ? "btn-block" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <button
      type={type}
      className={classes}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? <span className="spinner" aria-hidden /> : null}
      {children}
    </button>
  );
}

/* ------------------------------------------------------------------- field */

interface FieldProps {
  label: string;
  htmlFor?: string;
  required?: boolean;
  hint?: string;
  error?: string;
  children: ReactNode;
}

export function Field({ label, htmlFor, required, hint, error, children }: FieldProps) {
  const { t } = useI18n();
  return (
    <div className="field">
      <label className="field-label" htmlFor={htmlFor}>
        {label}
        {required ? <span className="req" aria-hidden> *</span> : null}
      </label>
      {children}
      {hint ? <p className="hint">{hint}</p> : null}
      {error ? (
        <p className="field-error" role="alert">
          <IconAlert size={14} />
          {error}
        </p>
      ) : null}
      {required ? <span className="sr-only">{t("common.required")}</span> : null}
    </div>
  );
}

export function Input({
  invalid,
  className = "",
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }) {
  return (
    <input
      className={`input ${className}`}
      aria-invalid={invalid || undefined}
      {...rest}
    />
  );
}

export function Textarea({
  invalid,
  className = "",
  ...rest
}: TextareaHTMLAttributes<HTMLTextAreaElement> & { invalid?: boolean }) {
  return (
    <textarea
      className={`textarea ${className}`}
      aria-invalid={invalid || undefined}
      {...rest}
    />
  );
}

export function Select({
  className = "",
  children,
  ...rest
}: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={`select ${className}`} {...rest}>
      {children}
    </select>
  );
}

export function Switch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <label className="switch">
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span className="switch-track" aria-hidden />
      <span>{label}</span>
    </label>
  );
}

/* --------------------------------------------------------------- page head */

export function PageHead({
  title,
  subtitle,
  actions,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="page-head">
      <div className="page-title">
        <h1>{title}</h1>
        {subtitle ? <p className="muted">{subtitle}</p> : null}
      </div>
      {actions ? <div className="cluster">{actions}</div> : null}
    </div>
  );
}

/* -------------------------------------------------------------------- card */

export function Card({
  children,
  className = "",
  style,
}: {
  children: ReactNode;
  className?: string;
  style?: React.CSSProperties;
}) {
  return <section className={`card ${className}`} style={style}>{children}</section>;
}

export function CardHead({
  title,
  subtitle,
  actions,
  style,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  style?: React.CSSProperties;
}) {
  return (
    <header className="card-head" style={style}>
      <div className="stack stack-sm">
        <h3>{title}</h3>
        {subtitle ? <p className="muted">{subtitle}</p> : null}
      </div>
      {actions ? <div className="cluster">{actions}</div> : null}
    </header>
  );
}

export function CardBody({
  children,
  className = "",
  style,
}: {
  children: ReactNode;
  className?: string;
  style?: React.CSSProperties;
}) {
  return <div className={`card-body ${className}`} style={style}>{children}</div>;
}

export function CardFoot({ children, style }: { children: ReactNode; style?: React.CSSProperties }) {
  return <div className="card-foot" style={style}>{children}</div>;
}

/* ------------------------------------------------------------------- badge */

type BadgeVariant = "neutral" | "success" | "warning" | "danger" | "info" | "support";

export function Badge({
  variant = "neutral",
  children,
}: {
  variant?: BadgeVariant;
  children: ReactNode;
}) {
  return <span className={`badge badge-${variant}`}>{children}</span>;
}

export function ActiveBadge({ active }: { active: boolean }) {
  const { t } = useI18n();
  return (
    <Badge variant={active ? "success" : "neutral"}>
      <span className="dot" aria-hidden />
      {active ? t("common.active") : t("common.inactive")}
    </Badge>
  );
}

export function ReviewBadge({ status }: { status: string }) {
  const { t } = useI18n();
  const map: Record<string, { key: MessageKey; variant: BadgeVariant }> = {
    approved: { key: "review.approved", variant: "success" },
    pending: { key: "review.pending", variant: "warning" },
    rejected: { key: "review.rejected", variant: "danger" },
    draft: { key: "review.draft", variant: "neutral" },
  };
  const entry = map[status] ?? { key: "review.unknown" as MessageKey, variant: "neutral" as BadgeVariant };
  return <Badge variant={entry.variant}>{t(entry.key)}</Badge>;
}

export function MemberStatusBadge({ status }: { status: string }) {
  const { t } = useI18n();
  const map: Record<string, { key: MessageKey; variant: BadgeVariant }> = {
    active: { key: "memberStatus.active", variant: "success" },
    suspended: { key: "memberStatus.suspended", variant: "warning" },
    revoked: { key: "memberStatus.revoked", variant: "danger" },
  };
  const entry = map[status] ?? {
    key: "common.unknown" as MessageKey,
    variant: "neutral" as BadgeVariant,
  };
  return <Badge variant={entry.variant}>{t(entry.key)}</Badge>;
}

/* ------------------------------------------------------------------- alert */

export function Alert({
  variant = "info",
  children,
}: {
  variant?: "info" | "success" | "warning" | "error";
  children: ReactNode;
}) {
  const Icon = variant === "error" || variant === "warning" ? IconAlert : IconInfo;
  return (
    <div className={`alert alert-${variant}`} role={variant === "error" ? "alert" : undefined}>
      <Icon size={18} />
      <div className="grow">{children}</div>
    </div>
  );
}

/* ------------------------------------------------------------------ states */

export function Spinner({ large }: { large?: boolean }) {
  const { t } = useI18n();
  return (
    <div className="state" role="status">
      <span className={`spinner ${large ? "spinner-lg" : ""}`} aria-hidden />
      <span>{t("common.loading")}</span>
    </div>
  );
}

export function SkeletonLines({ count = 3 }: { count?: number }) {
  return (
    <div aria-hidden>
      {Array.from({ length: count }, (_, index) => (
        <div
          key={index}
          className="skeleton skeleton-line"
          style={{ width: `${90 - index * 12}%` }}
        />
      ))}
    </div>
  );
}

export function EmptyState({
  title,
  body,
  action,
}: {
  title: string;
  body?: string;
  action?: ReactNode;
}) {
  return (
    <div className="state">
      <span className="state-icon" aria-hidden>
        <IconInfo size={24} />
      </span>
      <p className="state-title">{title}</p>
      {body ? <p className="muted">{body}</p> : null}
      {action}
    </div>
  );
}

export function ErrorState({
  error,
  onRetry,
  message,
}: {
  error?: unknown;
  onRetry?: () => void;
  message?: string;
}) {
  const { t } = useI18n();
  const text = message ?? t(errorMessageKey(error));
  return (
    <div className="state" role="alert">
      <span className="state-icon" aria-hidden>
        <IconAlert size={24} />
      </span>
      <p className="state-title">{t("state.errorTitle")}</p>
      <p className="muted">{text}</p>
      {onRetry ? (
        <Button variant="secondary" size="sm" onClick={onRetry}>
          {t("common.retry")}
        </Button>
      ) : null}
    </div>
  );
}

export function PermissionDenied() {
  const { t } = useI18n();
  return (
    <div className="state">
      <span className="state-icon" aria-hidden>
        <IconLock size={24} />
      </span>
      <p className="state-title">{t("state.deniedTitle")}</p>
      <p className="muted">{t("state.deniedBody")}</p>
    </div>
  );
}

export function NotFoundState({ title, body }: { title?: string; body?: string }) {
  const { t } = useI18n();
  return (
    <div className="state">
      <span className="state-icon" aria-hidden>
        <IconInfo size={24} />
      </span>
      <p className="state-title">{title ?? t("state.notFoundTitle")}</p>
      <p className="muted">{body ?? t("state.notFoundBody")}</p>
    </div>
  );
}

/* ------------------------------------------------------------------- modal */

export function Modal({
  open,
  title,
  onClose,
  children,
  footer,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const { t } = useI18n();
  // True after hydration, without scheduling a render from inside an effect.
  const mounted = useSyncExternalStore(noopSubscribe, () => true, () => false);
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panelRef.current?.focus();
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previous;
    };
  }, [open, onClose]);

  if (!open || !mounted) return null;

  return createPortal(
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        ref={panelRef}
        tabIndex={-1}
      >
        <header className="modal-head">
          <h3 id={titleId}>{title}</h3>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            <span className="sr-only">{t("common.close")}</span>
            <span aria-hidden>✕</span>
          </button>
        </header>
        <div className="modal-body">{children}</div>
        {footer ? <footer className="modal-foot">{footer}</footer> : null}
      </div>
    </div>,
    document.body,
  );
}

/* -------------------------------------------------------------------- tabs */

export interface TabItem {
  id: string;
  label: string;
}

export function Tabs({
  items,
  value,
  onChange,
  label,
  baseId: baseIdProp,
}: {
  items: TabItem[];
  value: string;
  onChange: (id: string) => void;
  label: string;
  /** Shared id prefix so `<TabPanel baseId>` can wire `aria-controls`. */
  baseId?: string;
}) {
  const generated = useId();
  const baseId = baseIdProp ?? generated;
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  function activate(index: number) {
    const item = items[index];
    if (!item) return;
    onChange(item.id);
    refs.current[item.id]?.focus();
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLButtonElement>, index: number) {
    const rtl =
      typeof document !== "undefined" && document.documentElement.dir === "rtl";
    const nextKey = rtl ? "ArrowLeft" : "ArrowRight";
    const prevKey = rtl ? "ArrowRight" : "ArrowLeft";
    if (event.key === nextKey) {
      event.preventDefault();
      activate((index + 1) % items.length);
    } else if (event.key === prevKey) {
      event.preventDefault();
      activate((index - 1 + items.length) % items.length);
    } else if (event.key === "Home") {
      event.preventDefault();
      activate(0);
    } else if (event.key === "End") {
      event.preventDefault();
      activate(items.length - 1);
    }
  }

  return (
    <div className="tabs" role="tablist" aria-label={label}>
      {items.map((item, index) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            ref={(node) => {
              refs.current[item.id] = node;
            }}
            type="button"
            role="tab"
            id={`${baseId}-${item.id}`}
            aria-selected={selected}
            aria-controls={`${baseId}-${item.id}-panel`}
            tabIndex={selected ? 0 : -1}
            className="tab"
            onClick={() => onChange(item.id)}
            onKeyDown={(event) => handleKeyDown(event, index)}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}

export function TabPanel({
  id,
  baseId,
  hidden,
  children,
}: {
  id: string;
  baseId?: string;
  hidden?: boolean;
  children: ReactNode;
}) {
  return (
    <div
      role="tabpanel"
      id={baseId ? `${baseId}-${id}-panel` : undefined}
      aria-labelledby={baseId ? `${baseId}-${id}` : undefined}
      tabIndex={0}
      hidden={hidden}
    >
      {children}
    </div>
  );
}

/* ---------------------------------------------------------- async boundary */

export function AsyncBoundary({
  loading,
  error,
  onRetry,
  empty,
  emptyTitle,
  emptyBody,
  emptyAction,
  children,
}: {
  loading: boolean;
  error: unknown;
  onRetry?: () => void;
  empty?: boolean;
  emptyTitle?: string;
  emptyBody?: string;
  emptyAction?: ReactNode;
  children: ReactNode;
}) {
  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={onRetry} />;
  if (empty) {
    return (
      <EmptyState
        title={emptyTitle ?? ""}
        body={emptyBody}
        action={emptyAction}
      />
    );
  }
  return <>{children}</>;
}
