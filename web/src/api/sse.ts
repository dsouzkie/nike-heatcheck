/**
 * Hand-typed Server-Sent Events (SSE) parser for core-api /v1/agent/chat (ADR-0022, ADR-0026).
 *
 * Supports fetch() ReadableStream consumption (not EventSource, which cannot send POST + Bearer),
 * arbitrary chunk boundaries, CRLF and LF line endings, multi-line data fields, ignoring unknown
 * future event types, and rejecting unknown schema_version values.
 */

export const SUPPORTED_SSE_SCHEMA_VERSION = "1.0";

export type AgentSseErrorCode =
  | "RATE_LIMITED"
  | "BUDGET_EXCEEDED"
  | "PROVIDER_ERROR"
  | "TIMEOUT"
  | "INVALID_REQUEST"
  | "CANCELLED"
  | "UNKNOWN_SCHEMA_VERSION";

export interface SseStartPayload {
  schema_version: string;
  trace_id?: string;
  model_version?: string;
}

export interface SseToolCallPayload {
  schema_version: string;
  tool: string;
  arguments: Record<string, unknown>;
}

export interface SseToolResultPayload {
  schema_version: string;
  tool: string;
  summary?: string;
  ok?: boolean;
}

export interface SseFinalPayload {
  schema_version: string;
  answer: string;
  verified: boolean;
  regenerated?: boolean;
  unverified_numbers?: string[];
  model_version?: string;
}

export interface SseDonePayload {
  schema_version: string;
  iterations?: number;
  estimated_cost_usd?: number;
}

export interface SseErrorPayload {
  schema_version?: string;
  code: AgentSseErrorCode | string;
  message: string;
  retry_after_seconds?: number;
}

export type AgentSseEvent =
  | { type: "start"; data: SseStartPayload }
  | { type: "tool_call"; data: SseToolCallPayload }
  | { type: "tool_result"; data: SseToolResultPayload }
  | { type: "final"; data: SseFinalPayload }
  | { type: "done"; data: SseDonePayload }
  | { type: "error"; data: SseErrorPayload };

const KNOWN_EVENTS = new Set([
  "start",
  "tool_call",
  "tool_result",
  "final",
  "done",
  "error",
]);

export class SseProtocolError extends Error {
  readonly code: AgentSseErrorCode;

  constructor(code: AgentSseErrorCode, message: string) {
    super(message);
    this.name = "SseProtocolError";
    this.code = code;
  }
}

/**
 * Stateful incremental SSE frame parser for streaming fetch() responses.
 */
export class AgentSseParser {
  private buffer = "";

  /** Feed a decoded text chunk and return all complete, recognized events parsed so far. */
  push(chunk: string): AgentSseEvent[] {
    // Normalize CRLF and bare CR to LF
    this.buffer += chunk.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    const events: AgentSseEvent[] = [];

    let sepIndex = this.buffer.indexOf("\n\n");
    while (sepIndex !== -1) {
      const rawFrame = this.buffer.slice(0, sepIndex);
      this.buffer = this.buffer.slice(sepIndex + 2);
      const parsed = this.parseFrame(rawFrame);
      if (parsed !== null) {
        events.push(parsed);
      }
      sepIndex = this.buffer.indexOf("\n\n");
    }
    return events;
  }

  /** Flush any trailing frame at EOF if non-empty. */
  flush(): AgentSseEvent[] {
    if (this.buffer.trim().length === 0) {
      this.buffer = "";
      return [];
    }
    const raw = this.buffer;
    this.buffer = "";
    const parsed = this.parseFrame(raw);
    return parsed ? [parsed] : [];
  }

  private parseFrame(rawFrame: string): AgentSseEvent | null {
    const lines = rawFrame.split("\n");
    let eventType = "message";
    const dataLines: string[] = [];

    for (const line of lines) {
      if (line.length === 0 || line.startsWith(":")) {
        continue; // SSE comment / heartbeat
      }
      const colonIdx = line.indexOf(":");
      const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
      let value = colonIdx === -1 ? "" : line.slice(colonIdx + 1);
      if (value.startsWith(" ")) {
        value = value.slice(1);
      }
      if (field === "event") {
        eventType = value.trim();
      } else if (field === "data") {
        dataLines.push(value);
      }
    }

    if (dataLines.length === 0) {
      return null;
    }

    // Forward-compatible: ignore unknown event types silently
    if (!KNOWN_EVENTS.has(eventType)) {
      return null;
    }

    const joined = dataLines.join("\n");
    let payload: Record<string, unknown>;
    try {
      payload = JSON.parse(joined) as Record<string, unknown>;
    } catch {
      throw new SseProtocolError(
        "INVALID_REQUEST",
        `Malformed JSON in SSE ${eventType} frame`,
      );
    }

    const schemaVersion = payload.schema_version;
    if (
      typeof schemaVersion === "string" &&
      schemaVersion !== SUPPORTED_SSE_SCHEMA_VERSION
    ) {
      throw new SseProtocolError(
        "UNKNOWN_SCHEMA_VERSION",
        `Unsupported SSE schema_version: ${schemaVersion} (expected ${SUPPORTED_SSE_SCHEMA_VERSION})`,
      );
    }

    return {
      type: eventType,
      data: payload,
    } as unknown as AgentSseEvent;
  }
}
