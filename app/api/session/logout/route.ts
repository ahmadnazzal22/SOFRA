import { cookies } from "next/headers";
import { isSameOriginRequest } from "@/app/lib/origin";
import {
  ACCESS_COOKIE,
  REFRESH_COOKIE,
} from "@/app/lib/session-cookies";
import {
  BackendUnavailableError,
  backendFailure,
  callBackend,
  invalidOrigin,
} from "@/app/lib/upstream";

const SIGN_OUT_UNAVAILABLE =
  "Authentication service is unavailable. Try signing out again.";

export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) {
    return invalidOrigin();
  }

  const cookieStore = await cookies();
  const accessToken = cookieStore.get(ACCESS_COOKIE)?.value;
  const refreshToken = cookieStore.get(REFRESH_COOKIE)?.value;
  let upstreamStatus = 204;

  if (accessToken || refreshToken) {
    let result;
    try {
      result = await callBackend("/auth/logout", {
        method: "POST",
        headers: {
          ...(accessToken ? { authorization: `Bearer ${accessToken}` } : {}),
          "content-type": "application/json",
          accept: "application/json",
        },
        body: JSON.stringify({ refresh_token: refreshToken ?? null }),
      });
    } catch (error) {
      if (error instanceof BackendUnavailableError) {
        return Response.json({ detail: SIGN_OUT_UNAVAILABLE }, { status: 502 });
      }
      throw error;
    }
    if (!result.ok && result.status !== 401) {
      return backendFailure(result);
    }
    upstreamStatus = 204;
  }

  cookieStore.delete(ACCESS_COOKIE);
  cookieStore.delete(REFRESH_COOKIE);
  return new Response(null, { status: upstreamStatus });
}
