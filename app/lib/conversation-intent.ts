"use client";

import { parseRequest, normalizeArabic } from "./arabic-query";

/**
 * Deterministic Arabic/English intent reading for the marketplace conversation.
 * It only classifies what the customer asked for; all facts shown afterwards
 * come from the backend tools, never from generated text.
 */
export type IntentAction =
  | "greet"
  | "help"
  | "search"
  | "browse"
  | "menu"
  | "cart"
  | "checkout"
  | "track"
  | "cancel"
  | "order"
  | "complain"
  | "thanks"
  | "medical"
  | "unknown";

export type Interpretation = {
  action: IntentAction;
  query: string;
  nearby: boolean;
  people: number | null;
  maxPrice: number | null;
  city: string | null;
  orderId: string | null;
  raw: string;
};

const CITIES = ["الزرقاء", "عمان", "عمّان", "اربد", "إربد", "العقبة", "مادبا", "السلط", "جرش", "عجلون", "الكرك", "معان"];

// All patterns read `normalizeArabic` output: hamza forms become bare alef and
// word-final ta marbuta becomes ha, so match those spellings.
const TRACK = /وين طلبي|وين الطلب|طلبي وين|حاله الطلب|حالة الطلب|تتبع|وصل طلبي|وين وصل|تفاصيل الطلب|order status|where is my order|track my order|track/;
const CANCEL = /الغاء|الغي|ألغي|الغاء الطلب|cancel/;
const CART = /سلتي|السله|السلة|سله|سلة|كم صار|المجموع|شو في بالسله|شو طلبت|what's in my cart|my cart/;
const CHECKOUT = /خلص|أكمل الطلب|اكمل الطلب|أكد الطلب|اكد الطلب|تاكيد|تأكيد|ادفع|الدفع|احسبلي|احسب|checkout|confirm/;
// Diacritic stripping turns "قائمة" into "قايمة", so match the stem, not the
// fully vocalised spelling.
const MENU = /قايم|قائم|منيو|menu/;
// Medical/safety questions must never become a catalog search in the UI.
// Match strong medical signals only (dose, drug, symptoms, diagnosis), never
// a lone food word such as "سكر" in "بدون سكر".
const MEDICAL = /جرع[هة]|دواء|ادويه|أدوية|بنادول|باراسيتامول|مسكن|مضاد حيوي|تشخيص|اعراض|أعراض|مرض|دكتور|صيدلي|طوارئ|اسعاف|إسعاف|ضغط الدم|ارتفاع الضغط|انخفاض الضغط|سكري|حراره|حرارة|التهاب|المعدة|وجع|صداع|اسهال|إسهال|استفراغ|قيء|حساسيه|حساسية|دوخه|دوخة|تسمم|جرعه|dose|dosage|symptom|diagnos|medicine|drug|doctor|emergency/;
const BROWSE = /اقترح|اقتراح|مطاعم|وش عندكم|شو عندكم|خيارات|recommend|suggest|restaurants|browse/;
const HELP = /ساعدني|مساعده|مساعدة|شو بتعرف|وش تعرف|how does|help/;
const LEDGER = /كيف بقدر|كيف بستخدم|شو الخطوات|how do i|how to/;
const COMPLAINT = /تاخر|تأخر|متاخر|متأخر|متاخره|بارد|غلط|مشكله|مشكلة|اشتكي|بشتكي|زعلان|بدي اعرف شو صار|complaint|late|wrong order/;
const GENERIC_FOOD = /اكل|آكل|وجبة|وجبه|اشي|إشي|جوعان|جوعانة|جوعانه|مشبع|سناك|food|hungry/;
// Arabic letters are not `\w` in JavaScript, so `\b` never matches after an
// Arabic word. End the greeting/order/thanks patterns with a space-or-end lookahead.
const ORDER = /^(?:(?:بدي|ابي|أبي|يمكن|ممكن)\s+)?(?:اطلب|أطلب|بطلب|اوردر|أوردر|order)(?=\s|$)|اطلبلي|أطلبلي|بدي اوردر/;
const THANKS = /^(?:شكرا|شكراً|مشكور|مشكورة|مشكوره|يعطيك العافيه|يعطيك العافية|thanks|thank you|thx)(?=\s|$)/;
const GREETING = /^(?:مرحبا|مرحباً|هلا|هلا والله|هلا فيك|يا هلا|السلام عليكم|صباح الخير|صباح الفل|مساء الخير|مساء الفل|كيفك|كيف حالك|شو اخبارك|شو الاخبار|شو الأخبار|هاي|hi|hello|hey)(?=\s|$)/;

export function stripMenuWords(value: string): string {
  return value
    .replace(/قايم[هة]?|قائم[هة]?|المنيو|منيو|menu/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function interpretMessage(raw: string): Interpretation {
  const normalized = normalizeArabic(raw);
  const parsed = parseRequest(raw);

  const city = CITIES.find((candidate) => normalized.includes(normalizeArabic(candidate))) ?? null;
  const orderId =
    raw.match(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i)?.[0] ?? null;

  const base = {
    query: parsed.query,
    nearby: parsed.nearby,
    people: parsed.people,
    maxPrice: parsed.maxPrice,
    city,
    orderId,
    raw,
  };

  if (MEDICAL.test(normalized)) return { ...base, action: "medical" };
  if (TRACK.test(normalized)) return { ...base, action: "track" };
  if (CANCEL.test(normalized)) return { ...base, action: "cancel" };
  if (THANKS.test(normalized)) return { ...base, action: "thanks" };
  if (CHECKOUT.test(normalized)) return { ...base, action: "checkout" };
  if (CART.test(normalized)) return { ...base, action: "cart" };
  if (MENU.test(normalized)) return { ...base, action: "menu" };
  if (BROWSE.test(normalized) && !base.query) return { ...base, action: "browse" };

  if (GREETING.test(normalized) && normalized.split(" ").length <= 6) {
    return { ...base, action: "greet" };
  }
  if (HELP.test(normalized) && !base.query) return { ...base, action: "help" };
  if (LEDGER.test(normalized) && !base.query) return { ...base, action: "help" };
  if (COMPLAINT.test(normalized)) return { ...base, action: "complain" };
  if (ORDER.test(normalized) && !base.query) return { ...base, action: "order" };
  if (base.query) return { ...base, action: "search" };
  // "بدي آكل اشي" has no dish name, but it is still a request for options.
  if (GENERIC_FOOD.test(normalized)) return { ...base, action: "browse" };
  if (base.nearby || base.maxPrice) return { ...base, action: "browse" };
  return { ...base, action: "unknown" };
}
