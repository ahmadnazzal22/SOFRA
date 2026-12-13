"use client";

import { ApiError, requestJson } from "./api";

/**
 * Client for the authenticated assistant chat turn.
 *
 * The reply comes from the backend runtime, which selects the local Ollama
 * model and runs the read-only catalog tools. The browser never invents a
 * reply and never labels a fixed script as model output.
 */
export type AssistantHistoryMessage = {
  role: "user" | "assistant";
  content: string;
};

type AssistantChatResponse = {
  answer: string;
  tools_used: string[];
  provider: string | null;
  model: string | null;
  answer_source?: "model" | "policy";
};

export type AssistantLiveReply = {
  answer: string;
  toolsUsed: string[];
  provider: string | null;
  model: string | null;
  answerSource: "model" | "policy";
};

export class AssistantUnavailableError extends Error {
  readonly reason: "timeout" | "network" | "provider" | "disabled";

  constructor(reason: AssistantUnavailableError["reason"]) {
    super(reason);
    this.name = "AssistantUnavailableError";
    this.reason = reason;
  }
}

const TIMEOUT_MS = 75_000;

export async function askAssistant(
  message: string,
  history: AssistantHistoryMessage[],
  signal?: AbortSignal,
): Promise<AssistantLiveReply> {
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
  }, TIMEOUT_MS);

  const timeoutSignal = AbortSignal.timeout(TIMEOUT_MS);
  const combined =
    signal === undefined ? timeoutSignal : AbortSignal.any([signal, timeoutSignal]);

  try {
    const response = await requestJson<AssistantChatResponse>(
      "/api/console/assistant/chat",
      {
        method: "POST",
        body: JSON.stringify({ message, history }),
        signal: combined,
      },
    );
    return {
      answer: response.answer,
      toolsUsed: response.tools_used ?? [],
      provider: response.provider ?? null,
      model: response.model ?? null,
      answerSource: response.answer_source ?? "model",
    };
  } catch (error) {
    if (timedOut) throw new AssistantUnavailableError("timeout");
    if (error instanceof ApiError) {
      if (error.status === 503) throw new AssistantUnavailableError("disabled");
      if (error.status === 0) {
        throw new AssistantUnavailableError("network");
      }
      throw new AssistantUnavailableError("provider");
    }
    throw new AssistantUnavailableError("network");
  } finally {
    clearTimeout(timer);
  }
}
