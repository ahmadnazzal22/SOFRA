"use client";

import { ApiError, requestJson } from "./api";
import { fetchBranches, searchCatalog as searchPublicCatalog } from "./catalog";
import type { Branch, CustomerOrder, SearchResponse } from "./types";

/**
 * Thin client over the backend's assistant tool surface
 * (`POST /assistant/tools/execute`, reached through the authenticated BFF).
 *
 * The conversation never invents data: every card on screen comes from one of
 * these tool results, and every order mutation is performed by the backend.
 *
 * The tool surface is only enabled in the backend's test environment, so when
 * it answers "available only in the test environment" the same read-only data
 * is fetched from the public catalog endpoints instead. Nothing is fabricated
 * and no protected endpoint is bypassed — both paths are real backend reads.
 */
export type ToolName =
  | "search_catalog"
  | "search_restaurants"
  | "check_delivery"
  | "track_order";

type ToolEnvelope<T> = { tool_name: ToolName; result: T };

type AssistantCapabilities = { tools?: boolean; chat?: boolean };

/**
 * The tool surface is only served in the backend's test environment, and the
 * backend exposes that fact as an authenticated capability read. The probe is
 * made once per page load so the first message never provokes the gate's 503;
 * a probe failure falls back to trying the tool (the previous behaviour), so an
 * older backend or a transient error cannot break the conversation.
 */
let toolSurfaceGated = false;
let capabilityProbe: Promise<boolean> | null = null;

function toolSurfaceEnabled(): Promise<boolean> {
  if (!capabilityProbe) {
    capabilityProbe = requestJson<AssistantCapabilities>(
      "/api/console/assistant/capabilities",
    )
      .then((capabilities) => capabilities.tools === true)
      .catch(() => true);
  }
  return capabilityProbe;
}

class ToolSurfaceGate extends Error {
  constructor() {
    super("The assistant tool surface is test-only in this environment.");
  }
}

function toolUnavailable(error: unknown): boolean {
  if (error instanceof ToolSurfaceGate) return true;
  const gated =
    error instanceof ApiError &&
    error.status === 503 &&
    /test environment|not configured|unavailable/i.test(error.message);
  if (gated) toolSurfaceGated = true;
  return gated;
}

async function runTool<T>(toolName: ToolName, args: Record<string, unknown>) {
  if (toolSurfaceGated) throw new ToolSurfaceGate();
  if (!(await toolSurfaceEnabled())) {
    toolSurfaceGated = true;
    throw new ToolSurfaceGate();
  }
  const envelope = await requestJson<ToolEnvelope<T>>(
    "/api/console/assistant/tools/execute",
    {
      method: "POST",
      body: JSON.stringify({ tool_name: toolName, arguments: args }),
    },
  );
  return envelope.result;
}

export type CatalogQuery = {
  query?: string | null;
  browse?: boolean;
  city?: string | null;
  district?: string | null;
  maxPrice?: number | null;
  latitude?: number | null;
  longitude?: number | null;
  radiusM?: number;
  limit?: number;
};

export async function searchCatalog(input: CatalogQuery) {
  const args: Record<string, unknown> = { limit: input.limit ?? 12 };
  const query = input.query?.trim();
  if (query) args.query = query;
  if (input.browse) args.browse = true;
  if (input.city) args.city = input.city;
  if (input.district) args.district = input.district;
  if (input.maxPrice && input.maxPrice > 0) args.max_price = input.maxPrice;
  if (
    typeof input.latitude === "number" &&
    typeof input.longitude === "number"
  ) {
    args.latitude = input.latitude;
    args.longitude = input.longitude;
    args.radius_m = input.radiusM ?? 15000;
  }

  try {
    return await runTool<SearchResponse>("search_catalog", args);
  } catch (error) {
    // A tool contract mismatch (for example an argument range the deployed
    // backend rejects) must not surface as a dead end: the same read-only
    // catalog data is available through the public search endpoint.
    if (
      !toolUnavailable(error) &&
      !(error instanceof ApiError && error.status === 422)
    ) {
      throw error;
    }
    return searchPublicCatalog({
      q: query,
      browse: input.browse,
      city: input.city ?? undefined,
      district: input.district ?? undefined,
      maxPrice: input.maxPrice ?? undefined,
      latitude: input.latitude ?? undefined,
      longitude: input.longitude ?? undefined,
      radiusM: input.radiusM,
      limit: input.limit ?? 12,
    });
  }
}

export async function searchRestaurants(input: {
  city?: string | null;
  district?: string | null;
  limit?: number;
}) {
  const args: Record<string, unknown> = { limit: input.limit ?? 12 };
  if (input.city) args.city = input.city;
  if (input.district) args.district = input.district;

  try {
    return await runTool<{ results: Branch[] }>("search_restaurants", args);
  } catch (error) {
    if (!toolUnavailable(error)) throw error;
    const results = await fetchBranches({
      city: input.city ?? undefined,
      district: input.district ?? undefined,
      limit: input.limit ?? 12,
    });
    return { results };
  }
}

export function trackOrder(orderId: string) {
  return runTool<CustomerOrder>("track_order", { order_id: orderId });
}
