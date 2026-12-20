/**
 * Rendering helpers for catalog text and dish identity.
 *
 * The imported source keeps markdown artefacts inside item descriptions
 * (e.g. `"مناقيش الزعتر الطازجة Zaatar manakish --- **0.60 دينار أردني**"`).
 * They are stripped here rather than rewritten in the database: the catalogue
 * is owned by the ingestion pipeline, not by the storefront.
 */

const PRICE_ECHO =
  /[\d٠-٩]+(?:[.,][\d٠-٩]+)?\s*(?:دينار(?:\s*أردني)?|د\.أ|JOD|$)\s*$/iu;

export function cleanDescription(
  description: string | null | undefined,
  itemName?: string,
): string | null {
  if (!description) return null;
  let text = description
    .split(/\s*---+\s*/)[0]
    .replace(/\*\*|__|`/g, "")
    .replace(/^\s*[-*•]\s*/gm, "")
    .replace(/\s+/g, " ")
    .trim();

  // Drop a trailing "0.60 دينار أردني" echo of the price.
  const withoutPrice = text.replace(PRICE_ECHO, "").replace(/[\s\-–—:]+$/, "");
  if (withoutPrice.length >= 12) text = withoutPrice;
  text = text.trim();

  if (!text) return null;
  if (itemName && normalize(text) === normalize(itemName)) return null;
  return text;
}

function normalize(value: string): string {
  return value
    .toLowerCase()
    .replace(/[إأآ]/g, "ا")
    .replace(/ى/g, "ي")
    .replace(/ة/g, "ه")
    .replace(/[^\p{L}\p{N}]/gu, "");
}

/** Deterministic 0-5 bucket so a dish keeps the same plate colour everywhere. */
export function dishTone(seed: string): number {
  let hash = 0;
  for (let index = 0; index < seed.length; index += 1) {
    hash = (hash * 31 + seed.charCodeAt(index)) % 100_000;
  }
  return hash % 6;
}

export function dishInitial(name: string): string {
  const trimmed = name.trim();
  return trimmed.length > 0 ? Array.from(trimmed)[0] : "•";
}

/** Splits `"برجر ميكرز — فرع تجريبي 1"` into brand and branch labels. */
export function splitBranchName(name: string): { brand: string; branch: string } {
  const [brand, ...rest] = name.split("—");
  return {
    brand: brand.trim(),
    branch: rest.join("—").trim(),
  };
}

export function serviceStatusLabel(status: string): string {
  switch (status) {
    case "open":
      return "مفتوح الآن";
    case "closed":
      return "مغلق الآن";
    case "unavailable":
      return "غير متاح";
    default:
      return "حالة غير مؤكدة";
  }
}
