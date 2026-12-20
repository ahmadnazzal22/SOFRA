/** Public liveness probe for the customer frontend (deploy healthchecks). */
export async function GET() {
  return Response.json(
    { status: "ok" },
    { headers: { "cache-control": "no-store" } }
  );
}
