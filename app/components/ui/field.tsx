"use client";

import { useId } from "react";
import type { InputHTMLAttributes } from "react";
import "./ui.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("ui-");

type FieldProps = Omit<InputHTMLAttributes<HTMLInputElement>, "id"> & {
  label: string;
  hint?: string;
  error?: string;
  id?: string;
};

export function Field({
  label,
  hint,
  error,
  id,
  className,
  ...inputProps
}: FieldProps) {
  const generated = useId();
  const inputId = id ?? generated;
  const hintId = hint ? `${inputId}-hint` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;

  return (
    <div className={[s.field, className].filter(Boolean).join(" ")}>
      <label className={s.fieldLabel} htmlFor={inputId}>
        {label}
      </label>
      <input
        id={inputId}
        className={[s.input, error ? s.inputError : ""].filter(Boolean).join(" ")}
        aria-invalid={error ? true : undefined}
        aria-describedby={[hintId, errorId].filter(Boolean).join(" ") || undefined}
        {...inputProps}
      />
      {hint && !error ? (
        <p className={s.hint} id={hintId}>
          {hint}
        </p>
      ) : null}
      {error ? (
        <p className={s.error} id={errorId} role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
