import type {
  Branch,
  OpeningHour,
  PublicMenu,
  SearchResponse,
  SearchResult,
} from "./types";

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
    throw new CatalogError("تعذّر الوصول إلى خدمة سُفرة. تحقّق من الاتصال وحاول مرة أخرى.");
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
        : "لم تكتمل العملية. حاول مرة أخرى.";
    throw new CatalogError(translateDetail(detail), response.status);
  }
  if (payload === null) {
    throw new CatalogError("وصلت استجابة غير صالحة من الخدمة.", response.status);
  }
  return payload as T;
}

function translateDetail(detail: string): string {
  const known: Record<string, string> = {
    "Branch not found.": "لم نجد هذا الفرع ضمن المطاعم المنشورة.",
    "A query, location, or explicit catalog browse is required.":
      "اكتب اسم طبق أو حدّد موقعك للبحث.",
    "Latitude and longitude must be provided together.":
      "أرسل خط العرض وخط الطول معاً.",
  };
  return known[detail] ?? detail;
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
    throw new CatalogError("وصلت قائمة مطاعم غير متوقعة من الخدمة.");
  }
  return payload;
}

export async function fetchBranch(branchId: string, signal?: AbortSignal): Promise<Branch | null> {
  const branch = await getJson<unknown>(
    `/api/catalog/branches/${encodeURIComponent(branchId)}`,
    signal,
  );
  if (branch === null) return null;
  if (!isBranch(branch)) throw new CatalogError("وصلت بيانات فرع غير متوقعة.");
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
    throw new CatalogError("وصلت قائمة أصناف غير متوقعة.");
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
    throw new CatalogError("وصلت بيانات دوام غير متوقعة.");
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
    throw new CatalogError("وصلت نتائج بحث غير متوقعة من الخدمة.");
  }
  return {
    query: typeof payload.query === "string" ? payload.query : (trimmed ?? ""),
    results: payload.results,
  };
}
