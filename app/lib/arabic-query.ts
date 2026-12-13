/**
 * Arabic intent normalisation for the assistant.
 *
 * This is deliberately deterministic: it extracts a catalogue query plus a few
 * explicit intents (nearby, party size, price ceiling) so the UI can be honest
 * about what it understood. No generated text is involved.
 */

const STOP_WORDS = new Set([
  "أريد",
  "اريد",
  "ابي",
  "أبي",
  "ابغى",
  "أبغى",
  "بدي",
  "ممكن",
  "لو",
  "سمحت",
  "من",
  "فضلك",
  "عطني",
  "هات",
  "اقترح",
  "اقتراح",
  "ابحث",
  "بحث",
  "لي",
  "ل",
  "لنا",
  "مطعم",
  "مطعما",
  "مطاعم",
  "قريب",
  "قريبا",
  "قريبة",
  "قريباً",
  "بالقرب",
  "جنب",
  "حولنا",
  "الأقرب",
  "اقرب",
  "وجبة",
  "وجبه",
  "معي",
  "عندي",
  "ميزانيتي",
  "اكل",
  "أكل",
  "شي",
  "اشي",
  "إشي",
  "شيء",
  "لشخصين",
  "شخصين",
  "شخصان",
  "شخص",
  "واحد",
  "ثلاثة",
  "ثلاث",
  "أربع",
  "أربعة",
  "اربع",
  "أشخاص",
  "اشخاص",
  "اليوم",
  "لوحدي",
  "واحده",
  "وحدة",
  "دينار",
  "دنانير",
  "ليرة",
  "ليرات",
  "أقل",
  "اقل",
  "تحت",
  "بحدود",
  // Jordanian everyday fillers. They are not food words, so keeping them in
  // the catalog query would make a real dish look missing.
  "بطلب",
  "اطلب",
  "أطلب",
  "نطلب",
  "بدك",
  "بدكم",
  "بدكو",
  "بدنا",
  "بده",
  "بدها",
  "آكل",
  "ناكل",
  "تاكل",
  "غدا",
  "غداء",
  "عشا",
  "عشاء",
  "فطور",
  "اوردر",
  "أوردر",
  "جيب",
  "جيبلي",
  "جيبيني",
  "هاتلي",
  "اعطني",
  "أعطني",
  "عطيني",
  "عطني",
  "شو",
  "ايش",
  "إيش",
  "وش",
  "هلق",
  "هسع",
  "الآن",
  "حالا",
  "كمان",
  "وكمان",
  "برضو",
  "برضه",
  "بعد",
  "أيضا",
  "ايضا",
  "بس",
  "يعني",
  "طيب",
  "منيح",
  "كويس",
  "زاكي",
  "زاكية",
  "زاكيه",
  "لذيذ",
  "لذيذة",
  "لذيذه",
  "عندكم",
  "ما",
  "عندك",
  "عندكو",
  "جوعان",
  "جوعانة",
  "جوعانه",
  "مشبع",
  "مشبعه",
  "بليز",
  "بلييز",
  "تكرم",
  "لا",
  "خليني",
  "خليها",
  "خليه",
  "قصدي",
  "i",
  "i'd",
  "want",
  "wanna",
  "need",
  "some",
  "something",
  "anything",
  "please",
  "could",
  "can",
  "you",
  "me",
  "a",
  "an",
  "the",
  "for",
  "to",
  "eat",
  "food",
  "order",
  "get",
  "under",
  "below",
  "less",
  "than",
  "near",
  "nearby",
  "restaurant",
  "restaurants",
  "recommend",
  "suggest",
  "hello",
  "hi",
  "hey",
]);

export type ParsedRequest = {
  query: string;
  nearby: boolean;
  people: number | null;
  maxPrice: number | null;
};

export function normalizeArabic(message: string): string {
  return message
    .replace(/[\u0660-\u0669]/g, (digit) =>
      String(digit.charCodeAt(0) - 0x0660),
    )
    .replace(/[\u06f0-\u06f9]/g, (digit) =>
      String(digit.charCodeAt(0) - 0x06f0),
    )
    .toLocaleLowerCase("ar")
    .normalize("NFKD")
    .replace(/\u0640/g, "")
    .replace(/\p{M}/gu, "")
    .replace(/[إأآ]/g, "ا")
    .replace(/ى/g, "ي")
    .replace(/\u0629(?=\s|$)/g, "ه")
    .replace(/[؟?!،,.;:()[\]{}"«»]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function parseRequest(message: string): ParsedRequest {
  const normalized = normalizeArabic(message);

  const nearby = /قريب|بالقرب|جنب|حولي|الأقرب|اقرب/.test(normalized);

  const personMatch = normalized.match(
    /(?:شخصين|شخصان|شخص واحد|ثلاثة أشخاص|ثلاث اشخاص|أربع(?:ة)? أشخاص|اربع اشخاص|(\d+)\s*أشخاص)/,
  );
  const explicitPeople = personMatch?.[1] ? Number(personMatch[1]) : null;
  const people =
    explicitPeople ??
    (/شخصين|شخصان/.test(normalized)
      ? 2
      : /ثلاثة أشخاص|ثلاث اشخاص/.test(normalized)
        ? 3
        : /أربعة أشخاص|اربع اشخاص/.test(normalized)
          ? 4
          : null);

  // A budget needs either a ceiling word (أقل/تحت) or a currency word, so a
  // bare "2 شاورما" stays a quantity instead of turning into a price ceiling.
  const priceMatch =
    normalized.match(
      /(?:اقل|تحت|بحدود|بأقل|بـ|under|below|less than)\s*(?:من\s*)?(\d+(?:[.,]\d+)?)/,
    ) ??
    normalized.match(
      /(?:معي|عندي|ميزانيتي)\s*(\d+(?:[.,]\d+)?)\s*(?:ليرة|ليرات|دينار|دنانير|jod|jd)(?=\s|$)/,
    ) ??
    normalized.match(
      /(\d+(?:[.,]\d+)?)\s*(?:ليرة|ليرات|دينار|دنانير|jod|jd)(?=\s|$)/,
    );
  const maxPrice = priceMatch ? Number(priceMatch[1].replace(",", ".")) : null;

  // "بدي بيتزا لا خليني برجر" means the burger wins. Read only the part after
  // an explicit change-of-mind marker, so the forgotten request is not searched.
  const correction = normalized.match(
    /(?:^|\s)(?:قصدي|خليني|خليها|خليه|بدلها|بدله)\s+(.+)$/,
  );
  const querySource = correction ? correction[1] : normalized;

  const query = querySource
    .split(" ")
    .filter((word) => word && !STOP_WORDS.has(word))
    .join(" ");

  return {
    query,
    nearby,
    people,
    maxPrice: Number.isFinite(maxPrice) ? maxPrice : null,
  };
}

export function describeRequest(request: ParsedRequest): string | null {
  const parts: string[] = [];
  if (request.people) parts.push(`لـ${request.people} أشخاص`);
  if (request.maxPrice) parts.push(`بأقل من ${request.maxPrice} د.أ`);
  if (request.nearby) parts.push("حسب الأقرب");
  return parts.length > 0 ? parts.join(" · ") : null;
}
