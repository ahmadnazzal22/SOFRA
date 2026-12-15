/** Liveness probe for the customer frontend (deploy healthchecks). */
export function GET() {
  return Response.json({ status: "ok" });
}
