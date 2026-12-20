import type { ReactNode } from "react";
import "./ui.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("ui-");

export function EmptyState({
  icon,
  title,
  body,
  actions,
}: {
  icon?: ReactNode;
  title: string;
  body: string;
  actions?: ReactNode;
}) {
  return (
    <div className={s.empty}>
      {icon ? (
        <span className={s.emptyIcon} aria-hidden="true">
          {icon}
        </span>
      ) : null}
      <p className={s.emptyTitle}>{title}</p>
      <p className={s.emptyBody}>{body}</p>
      {actions ? <div className={s.emptyActions}>{actions}</div> : null}
    </div>
  );
}
