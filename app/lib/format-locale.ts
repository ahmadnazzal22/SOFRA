import type { Locale } from "./locale";
import { formatAmount, formatInteger } from "./format";

/**
 * Locale-aware presentation for the customer surfaces. Prices keep Western
 * digits in both languages (Jordanian convention); only the currency word,
 * distance units, clock period and weekday names change.
 */
export function priceFor(
  value: string | number | null | undefined,
  currency: string,
  locale: Locale,
): string {
  const label = locale === "en" ? currency : currency === "JOD" ? "د.أ" : currency;
  return `${formatAmount(value)} ${label}`;
}

export function distanceFor(meters: number | null, locale: Locale): string | null {
  if (meters === null || !Number.isFinite(meters)) return null;
  if (meters < 1000) {
    return locale === "en" ? `${formatInteger(Math.round(meters))} m` : `${formatInteger(Math.round(meters))} م`;
  }
  const value = formatAmount(meters / 1000);
  return locale === "en" ? `${value} km` : `${value} كم`;
}

export function clockFor(time: string | null, locale: Locale): string {
  if (!time) return "—";
  const [rawHour, rawMinute] = time.split(":");
  const hour = Number(rawHour);
  const minute = rawMinute ?? "00";
  if (!Number.isFinite(hour)) return time;
  const hour12 = hour % 12 === 0 ? 12 : hour % 12;
  if (locale === "en") {
    return `${hour12}:${minute.slice(0, 2)} ${hour >= 12 ? "PM" : "AM"}`;
  }
  return `${hour12}:${minute.slice(0, 2)} ${hour >= 12 ? "م" : "ص"}`;
}

const WEEKDAYS_AR = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت"];
const WEEKDAYS_EN = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

export function weekdayFor(day: number, locale: Locale): string {
  return (locale === "en" ? WEEKDAYS_EN : WEEKDAYS_AR)[day] ?? "";
}

export function dateFor(iso: string, locale: Locale): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat(locale === "en" ? "en-GB" : "ar-JO-u-nu-latn", {
    dateStyle: "medium",
  }).format(date);
}
