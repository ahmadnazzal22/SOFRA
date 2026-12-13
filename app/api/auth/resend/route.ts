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
  if (!payload || typeof payload.phone !== "string") {
    return validationFailure("Phone number is required.");
  }

  let result;
  try {
    result = await callBackend("/auth/resend-otp", {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({
        phone: payload.phone,
        purpose: payload.purpose === "password_reset" ? "password_reset" : "registration",
      }),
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
