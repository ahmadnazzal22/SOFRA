import { filteredSearch, proxyJson } from "@/app/lib/backend";

export async function GET(request: Request) {
  const requestUrl = new URL(request.url);
  const query = requestUrl.searchParams.get("q")?.trim() ?? "";
  const latitude = requestUrl.searchParams.get("latitude");
  const longitude = requestUrl.searchParams.get("longitude");
  const browse = requestUrl.searchParams.get("browse") === "true";

  if ((latitude === null) !== (longitude === null)) {
    return Response.json(
      { detail: "أرسل خط العرض وخط الطول معاً لتحديد الأقرب." },
      { status: 422 },
    );
  }
  if (!query && latitude === null && !browse) {
    return Response.json(
      { detail: "اكتب نوع الأكل أو اختر الموقع للبحث عن الخيارات القريبة." },
      { status: 422 },
    );
  }

  const forwarded = new URLSearchParams(filteredSearch(requestUrl));
  if (!forwarded.has("limit")) forwarded.set("limit", "12");
  if (latitude !== null && longitude !== null && !forwarded.has("radius_m")) {
    forwarded.set("radius_m", "15000");
  }
  return proxyJson("/catalog/search", forwarded.toString());
}
