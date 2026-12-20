import { proxyJson } from "@/app/lib/backend";

const BRANCH_KEYS = ["city", "district", "offset", "limit"] as const;

export async function GET(request: Request) {
  const requestUrl = new URL(request.url);
  const search = new URLSearchParams();
  for (const key of BRANCH_KEYS) {
    const value = requestUrl.searchParams.get(key);
    if (value !== null && value.trim() !== "") search.set(key, value);
  }
  if (!search.has("limit")) search.set("limit", "100");
  return proxyJson("/branches", search.toString());
}
