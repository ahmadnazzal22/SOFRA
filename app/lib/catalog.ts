import type {
  Branch,
  OpeningHour,
  PublicMenu,
  SearchResponse,
  SearchResult,
} from "./types";
import { currentLocale } from "./locale";

/** Pick the message for the active locale (errors can surface outside React). */
function catalogText(ar: string, en: string): string {
  return currentLocale() === "en" ? en : ar;
}

export class CatalogError extends Error {
  readonly status: number;

  constructor(message: string, status = 0) {
    super(message);
    this.name = "CatalogError";
    this.status = status;
  }
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { cache: "no-store", signal, headers: { accept: "application/json" } });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new CatalogError(
      catalogText(
        "تعذّر الوصول إلى خدمة سُفرة. تحقّق من الاتصال وحاول مرة أخرى.",
        "Could not reach SOFRA. Check your connection and try again.",
      ),
    );
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const detail =
      typeof payload === "object" && payload !== null && "detail" in payload && typeof payload.detail === "string"
        ? payload.detail
        : catalogText(
            "لم تكتمل العملية. حاول مرة أخرى.",
            "The operation could not be completed. Please try again.",
          );
    throw new CatalogError(translateDetail(detail), response.status);
  }
  if (payload === null) {
    throw new CatalogError(
      catalogText(
        "وصلت استجابة غير صالحة من الخدمة.",
        "The service returned an invalid response.",
      ),
      response.status,
    );
  }
  return payload as T;
}

function translateDetail(detail: string): string {
  const english = currentLocale() === "en";
  const known: Record<string, { ar: string; en: string }> = {
    "Branch not found.": {
      ar: "لم نجد هذا الفرع ضمن المطاعم المنشورة.",
      en: "We could not find this restaurant among the published restaurants.",
    },
    "A query, location, or explicit catalog browse is required.": {
      ar: "اكتب اسم طبق أو حدّد موقعك للبحث.",
      en: "Enter a dish name or set your location to search.",
    },
    "Latitude and longitude must be provided together.": {
      ar: "أرسل خط العرض وخط الطول معاً.",
      en: "Latitude and longitude must be provided together.",
    },
  };
  const entry = known[detail];
  if (entry) return english ? entry.en : entry.ar;
  // Unknown details from the service may be Arabic-only; do not leak them into an English UI.
  if (english && /[\u0600-\u06FF]/.test(detail)) {
    return "Something went wrong. Please try again.";
  }
  return detail;
}

export type BranchFilters = {
  city?: string;
  district?: string;
  limit?: number;
  offset?: number;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isBranch(value: unknown): value is Branch {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.name === "string" &&
    typeof value.is_test_data === "boolean" &&
    typeof value.is_active === "boolean"
  );
}

export async function fetchBranches(
  filters: BranchFilters = {},
  signal?: AbortSignal,
): Promise<Branch[]> {
  const params = new URLSearchParams();
  if (filters.city) params.set("city", filters.city);
  if (filters.district) params.set("district", filters.district);
  params.set("limit", String(filters.limit ?? 100));
  if (filters.offset) params.set("offset", String(filters.offset));
  const payload = await getJson<unknown>(`/api/catalog/branches?${params}`, signal);
  if (!Array.isArray(payload) || !payload.every(isBranch)) {
    throw new CatalogError(
      catalogText(
        "وصلت قائمة مطاعم غير متوقعة من الخدمة.",
        "The service returned an unexpected restaurant list.",
      ),
    );
  }
  return payload;
}

export async function fetchBranch(branchId: string, signal?: AbortSignal): Promise<Branch | null> {
  const branch = await getJson<unknown>(
    `/api/catalog/branches/${encodeURIComponent(branchId)}`,
    signal,
  );
  if (branch === null) return null;
  if (!isBranch(branch)) {
    throw new CatalogError(
      catalogText(
        "وصلت بيانات فرع غير متوقعة.",
        "The service returned unexpected restaurant data.",
      ),
    );
  }
  return branch;
}

function isPublicMenu(value: unknown): value is PublicMenu {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.name === "string" &&
    Array.isArray(value.categories) &&
    value.categories.every(
      (category) =>
        isRecord(category) &&
        typeof category.id === "string" &&
        typeof category.name === "string" &&
        Array.isArray(category.items) &&
        category.items.every(
          (item) =>
            isRecord(item) &&
            typeof item.id === "string" &&
            typeof item.name === "string" &&
            typeof item.price === "string" &&
            typeof item.currency === "string" &&
            typeof item.is_available === "boolean",
        ),
    )
  );
}

export async function fetchBranchMenu(
  branchId: string,
  signal?: AbortSignal,
): Promise<PublicMenu[]> {
  const payload = await getJson<unknown>(
    `/api/catalog/branches/${encodeURIComponent(branchId)}/menu`,
    signal,
  );
  if (!Array.isArray(payload) || !payload.every(isPublicMenu)) {
    throw new CatalogError(
      catalogText(
        "وصلت قائمة أصناف غير متوقعة.",
        "The service returned an unexpected menu.",
      ),
    );
  }
  return payload;
}

export async function fetchOpeningHours(
  branchId: string,
  signal?: AbortSignal,
): Promise<OpeningHour[]> {
  const payload = await getJson<unknown>(
    `/api/catalog/branches/${encodeURIComponent(branchId)}/hours`,
    signal,
  );
  if (!Array.isArray(payload)) {
    throw new CatalogError(
      catalogText(
        "وصلت بيانات دوام غير متوقعة.",
        "The service returned unexpected opening hours.",
      ),
    );
  }
  return payload as OpeningHour[];
}

export type SearchParams = {
  q?: string;
  latitude?: number;
  longitude?: number;
  radiusM?: number;
  limit?: number;
  city?: string;
  district?: string;
  browse?: boolean;
  maxPrice?: number;
  priceCurrency?: string;
};

function isSearchResult(value: unknown): value is SearchResult {
  return (
    isRecord(value) &&
    typeof value.branch_id === "string" &&
    typeof value.item_id === "string" &&
    typeof value.item_name === "string" &&
    typeof value.price === "string" &&
    typeof value.currency === "string" &&
    typeof value.is_available === "boolean"
  );
}

export async function searchCatalog(
  params: SearchParams,
  signal?: AbortSignal,
): Promise<SearchResponse> {
  const query = new URLSearchParams();
  const trimmed = params.q?.trim();
  if (trimmed) query.set("q", trimmed);
  if (params.latitude !== undefined && params.longitude !== undefined) {
    query.set("latitude", String(params.latitude));
    query.set("longitude", String(params.longitude));
  }
  if (params.radiusM !== undefined) query.set("radius_m", String(params.radiusM));
  if (params.limit !== undefined) query.set("limit", String(params.limit));
  if (params.city) query.set("city", params.city);
  if (params.district) query.set("district", params.district);
  if (params.browse) query.set("browse", "true");
  if (params.maxPrice !== undefined) query.set("max_price", String(params.maxPrice));
  if (params.priceCurrency) query.set("price_currency", params.priceCurrency);

  const payload = await getJson<unknown>(`/api/catalog/search?${query}`, signal);
  if (!isRecord(payload) || !Array.isArray(payload.results) || !payload.results.every(isSearchResult)) {
    throw new CatalogError(
      catalogText(
        "وصلت نتائج بحث غير متوقعة من الخدمة.",
        "The service returned unexpected search results.",
      ),
    );
  }
  return {
    query: typeof payload.query === "string" ? payload.query : (trimmed ?? ""),
    results: payload.results,
  };
}
