/**
 * Formatting helpers. Prices use Western digits deliberately (Jordanian market
 * convention and tabular alignment) while the surrounding copy stays Arabic;
 * callers wrap the output in `<bdi>` so mixed direction never reorders.
 */

const CURRENCY_LABELS: Record<string, string> = {
  JOD: "د.أ",
  USD: "$",
  EUR: "€",
  SAR: "ر.س",
  AED: "د.إ",
  QAR: "ر.ق",
  KWD: "د.ك",
  EGP: "ج.م",
};

const numberFormatter = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 3,
});

const integerFormatter = new Intl.NumberFormat("en-US", {
  maximumFractionDigits: 0,
});

export function currencyLabel(currency: string): string {
  return CURRENCY_LABELS[currency] ?? currency;
}

/** `0.600` → `0.6`, `1.25` → `1.25`, never depends on the device locale. */
export function formatAmount(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const amount = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(amount)) return "—";
  const fixed = amount.toFixed(3);
  const trimmed = fixed.replace(/(\.\d{2}\d*?)0+$/, "$1").replace(/\.?0+$/, "");
  const safe = trimmed === "" ? "0" : trimmed;
  return numberFormatter.format(Number(safe));
}

export function formatPrice(
  value: string | number | null | undefined,
  currency: string,
): string {
  return `${formatAmount(value)} ${currencyLabel(currency)}`;
}

export function formatInteger(value: number): string {
  return integerFormatter.format(value);
}

export function formatDistance(distance: number | null): string | null {
  if (distance === null || !Number.isFinite(distance)) return null;
  if (distance < 1000) return `${formatInteger(Math.round(distance))} م`;
  return `${formatAmount(distance / 1000)} كم`;
}

export function formatRadius(radius: number | null): string | null {
  if (radius === null) return null;
  return `${formatInteger(Math.round(radius / 1000))} كم`;
}

/** `"10:00:00"` → `"10:00 ص"`; midnight → `"12:00 ص"`. */
export function formatClock(time: string | null): string {
  if (!time) return "—";
  const [rawHour, rawMinute] = time.split(":");
  const hour = Number(rawHour);
  const minute = rawMinute ?? "00";
  if (!Number.isFinite(hour)) return time;
  const period = hour >= 12 ? "م" : "ص";
  const hour12 = hour % 12 === 0 ? 12 : hour % 12;
  return `${hour12}:${minute.slice(0, 2)} ${period}`;
}

const WEEKDAYS = [
  "الأحد",
  "الاثنين",
  "الثلاثاء",
  "الأربعاء",
  "الخميس",
  "الجمعة",
  "السبت",
];

export function weekdayName(day: number): string {
  return WEEKDAYS[day] ?? "";
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("ar-JO-u-nu-latn", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

/** Two significant units, e.g. `"١٢ صنف"` stays numeric and tabular. */
export function pluralizeArabic(count: number, one: string, many: string) {
  return count === 1 ? one : many;
}
