import type { CustomerOrder } from "./types";

export const STATUS_LABELS: Record<CustomerOrder["status"], string> = {
  pending: "بانتظار قبول المطعم",
  accepted: "قُبل الطلب",
  preparing: "قيد التحضير",
  ready: "جاهز للتسليم",
  out_for_delivery: "خرج للتوصيل",
  delivered: "تم التسليم",
  delivery_failed: "تعذّر التسليم",
  rejected: "رفض المطعم الطلب",
  cancelled: "أُلغي الطلب",
};

export const STATUS_TONES: Record<
  CustomerOrder["status"],
  "open" | "closed" | "neutral" | "accent"
> = {
  pending: "accent",
  accepted: "accent",
  preparing: "accent",
  ready: "accent",
  out_for_delivery: "accent",
  delivered: "open",
  delivery_failed: "closed",
  rejected: "closed",
  cancelled: "closed",
};

export function statusLabel(value: string): string {
  return STATUS_LABELS[value as CustomerOrder["status"]] ?? value;
}
