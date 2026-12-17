/** Liveness probe for the customer frontend (deploy healthchecks). */
import { verifyBackendConnectivity } from "@/app/lib/backend";

export async function GET() {
  const backend = await verifyBackendConnectivity();
  return Response.json({
    status: "ok",
    backend: {
      configured_url: backend.url,
      reachable: backend.ok,
      error: backend.error,
    },
  });
}
