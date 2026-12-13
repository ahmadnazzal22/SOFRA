import { proxyJson } from "@/app/lib/backend";

type Context = { params: Promise<{ branchId: string }> };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * The public API exposes branch listings but no public branch-by-id endpoint
 * (`/branches/{id}/profile` requires a token). The listing is the single public
 * source of branch identity, so the detail route resolves the branch from it
 * and returns `null` when the branch is not published.
 */
export async function GET(request: Request, context: Context) {
  const { branchId } = await context.params;
  if (!UUID.test(branchId)) return Response.json(null, { status: 200 });

  const upstream = await proxyJson("/branches", "limit=100");
  if (!upstream.ok) return upstream;

  const payload: unknown = await upstream.json();
  if (!Array.isArray(payload)) return Response.json(null, { status: 200 });
  const branch = payload.find(
    (row) =>
      typeof row === "object" &&
      row !== null &&
      (row as { id?: unknown }).id === branchId,
  );
  return Response.json(branch ?? null, {
    headers: { "cache-control": "no-store" },
  });
}
