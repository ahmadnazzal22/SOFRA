import { currencyLabel, formatAmount } from "@/app/lib/format";
import "./ui.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("ui-");

/** Price with an isolated currency label so mixed direction never reorders. */
export function Price({
  value,
  currency,
  className,
}: {
  value: string | number | null | undefined;
  currency: string;
  className?: string;
}) {
  return (
    <span className={[s.price, className].filter(Boolean).join(" ")}>
      <bdi>{formatAmount(value)}</bdi>
      <span className={s.priceCurrency}>{currencyLabel(currency)}</span>
    </span>
  );
}
