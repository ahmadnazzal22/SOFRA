import { isSameOriginRequest } from "@/app/lib/origin";
import {
  BackendUnavailableError,
  backendFailure,
  callBackend,
  invalidJsonBody,
  invalidOrigin,
  serviceUnavailable,
  validationFailure,
} from "@/app/lib/upstream";

export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) {
    return invalidOrigin();
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return invalidJsonBody();
  }

  const payload = body as Record<string, unknown> | null;
  if (
    !payload ||
    typeof payload.phone !== "string" ||
    typeof payload.password !== "string"
  ) {
    return validationFailure("Phone number and password are required.");
  }

  let result;
  try {
    result = await callBackend("/auth/register", {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({ phone: payload.phone, password: payload.password }),
    });
  } catch (error) {
    if (error instanceof BackendUnavailableError) return serviceUnavailable();
    throw error;
  }

  if (!result.ok) {
    return backendFailure(result);
  }

  return Response.json(result.payload ?? { ok: true }, { status: result.status });
}
