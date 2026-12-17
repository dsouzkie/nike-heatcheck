import { generateTraceparent } from "./client";
import {
  AgentSseParser,
  SseProtocolError,
  type AgentSseEvent,
  type SseFinalPayload,
} from "./sse";

export const MAX_AGENT_QUESTION_CHARS = 1000;
export const MAX_AGENT_HISTORY_TURNS = 6;

export interface StreamAgentRequest {
  question: string;
  userHistory: string[];
  token: string;
  signal?: AbortSignal;
  onEvent: (event: AgentSseEvent) => void;
}

export interface NormalizedFinalPayload {
  answer: string;
  verified: boolean;
  regenerated: boolean;
  unverifiedNumbers: string[];
  modelVersion?: string;
  returnedModelId?: string;
}

export function normalizeFinalPayload(
  raw: SseFinalPayload & Record<string, unknown>,
): NormalizedFinalPayload {
  const unverified = Array.isArray(raw.unverifiedNumbers)
    ? (raw.unverifiedNumbers as string[])
    : Array.isArray(raw.unverified_numbers)
      ? raw.unverified_numbers
      : [];
  const modelVersion =
    typeof raw.modelVersion === "string"
      ? raw.modelVersion
      : typeof raw.model_version === "string"
        ? raw.model_version
        : undefined;
  const returnedModelId =
    typeof raw.returnedModelId === "string"
      ? raw.returnedModelId
      : typeof raw.returned_model_id === "string"
        ? raw.returned_model_id
        : undefined;
  return {
    answer: raw.answer,
    verified: Boolean(raw.verified),
    regenerated: Boolean(raw.regenerated),
    unverifiedNumbers: unverified,
    modelVersion,
    returnedModelId,
  };
}

/**
 * Streams POST /v1/agent/chat over fetch() ReadableStream using AgentSseParser (ADR-0022).
 * Sends only user-authored prior turns (capped at MAX_AGENT_HISTORY_TURNS).
 */
export async function streamAgentChat(req: StreamAgentRequest): Promise<void> {
  const trimmedHistory = req.userHistory
    .slice(-MAX_AGENT_HISTORY_TURNS)
    .map((content) => ({ role: "user", content }));

  const res = await fetch("/v1/agent/chat", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${req.token}`,
      Accept: "text/event-stream",
      "Content-Type": "application/json",
      traceparent: generateTraceparent(),
    },
    body: JSON.stringify({
      question: req.question.slice(0, MAX_AGENT_QUESTION_CHARS),
      history: trimmedHistory,
    }),
    signal: req.signal,
  });

  if (!res.ok) {
    const retryAfter = res.headers.get("Retry-After");
    let detail = `Agent request failed (HTTP ${res.status})`;
    try {
      const json = (await res.json()) as { detail?: string; title?: string };
      detail = json.detail ?? json.title ?? detail;
    } catch {
      // keep fallback detail
    }
    if (res.status === 429) {
      req.onEvent({
        type: "error",
        data: {
          code: "RATE_LIMITED",
          message: retryAfter
            ? `Rate limited. Retry after ${retryAfter}s.`
            : detail,
          retry_after_seconds: retryAfter ? Number(retryAfter) : undefined,
        },
      });
      return;
    }
    req.onEvent({
      type: "error",
      data: {
        code:
          res.status === 401 || res.status === 403
            ? "UNAUTHORIZED"
            : "HTTP_ERROR",
        message: detail,
      },
    });
    return;
  }

  if (!res.body) {
    req.onEvent({
      type: "error",
      data: {
        code: "STREAM_ERROR",
        message: "Empty response stream from agent.",
      },
    });
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  const parser = new AgentSseParser();

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      const chunk = decoder.decode(value, { stream: true });
      const events = parser.push(chunk);
      for (const evt of events) {
        req.onEvent(evt);
      }
    }
    const tail = decoder.decode();
    if (tail) {
      for (const evt of parser.push(tail)) {
        req.onEvent(evt);
      }
    }
  } catch (err) {
    if (err instanceof SseProtocolError) {
      req.onEvent({
        type: "error",
        data: { code: err.code, message: err.message },
      });
      return;
    }
    throw err;
  }
}
