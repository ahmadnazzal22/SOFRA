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
    typeof payload.code !== "string" ||
    !/^[0-9]{6}$/.test(payload.code)
  ) {
    return validationFailure("Enter the 6-digit verification code.");
  }

  let result;
  try {
    result = await callBackend("/auth/verify-phone", {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({ phone: payload.phone, code: payload.code }),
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
