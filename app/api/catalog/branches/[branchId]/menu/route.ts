import { proxyJson } from "@/app/lib/backend";

type Context = { params: Promise<{ branchId: string }> };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function GET(_request: Request, context: Context) {
  const { branchId } = await context.params;
  if (!UUID.test(branchId)) {
    return Response.json({ detail: "معرّف فرع غير صالح." }, { status: 422 });
  }
  return proxyJson(
    `/branches/${encodeURIComponent(branchId)}/menu`,
    "",
  );
}
