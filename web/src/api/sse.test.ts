import { describe, expect, it } from "vitest";
import { AgentSseParser, SseProtocolError } from "./sse";

describe("AgentSseParser (ADR-0022 / ADR-0026)", () => {
  it("parses frames split arbitrarily across multiple chunks", () => {
    const parser = new AgentSseParser();
    const out1 = parser.push('event: start\ndata: {"schema_ver');
    expect(out1).toEqual([]);

    const out2 = parser.push('sion":"1.0","trace_id":"abc"}\n');
    expect(out2).toEqual([]);

    const out3 = parser.push(
      '\nevent: done\ndata: {"schema_version":"1.0","iterations":2}\n\n',
    );
    expect(out3).toEqual([
      { type: "start", data: { schema_version: "1.0", trace_id: "abc" } },
      { type: "done", data: { schema_version: "1.0", iterations: 2 } },
    ]);
  });

  it("handles CRLF line endings cleanly", () => {
    const parser = new AgentSseParser();
    const events = parser.push(
      'event: tool_call\r\ndata: {"schema_version":"1.0","tool":"explain_flag","arguments":{"familyId":"0828047"}}\r\n\r\n',
    );
    expect(events).toHaveLength(1);
    expect(events[0]).toEqual({
      type: "tool_call",
      data: {
        schema_version: "1.0",
        tool: "explain_flag",
        arguments: { familyId: "0828047" },
      },
    });
  });

  it("joins multi-line data fields before JSON parsing", () => {
    const parser = new AgentSseParser();
    const events = parser.push(
      'event: final\ndata: {"schema_version":"1.0",\ndata: "answer":"Risk is 31.2%",\ndata: "verified":true}\n\n',
    );
    expect(events).toHaveLength(1);
    expect(events[0].type).toBe("final");
    if (events[0].type === "final") {
      expect(events[0].data.answer).toBe("Risk is 31.2%");
      expect(events[0].data.verified).toBe(true);
    }
  });

  it("silently ignores unknown future event types", () => {
    const parser = new AgentSseParser();
    const events = parser.push(
      'event: future_telemetry\ndata: {"schema_version":"1.0","x":1}\n\n' +
        'event: done\ndata: {"schema_version":"1.0","iterations":1}\n\n',
    );
    expect(events).toEqual([
      { type: "done", data: { schema_version: "1.0", iterations: 1 } },
    ]);
  });

  it("throws SseProtocolError(UNKNOWN_SCHEMA_VERSION) when schema_version is unsupported", () => {
    const parser = new AgentSseParser();
    expect(() =>
      parser.push(
        'event: start\ndata: {"schema_version":"2.0","trace_id":"t1"}\n\n',
      ),
    ).toThrowError(SseProtocolError);

    try {
      const p2 = new AgentSseParser();
      p2.push('event: start\ndata: {"schema_version":"2.0"}\n\n');
    } catch (err) {
      expect(err).toBeInstanceOf(SseProtocolError);
      expect((err as SseProtocolError).code).toBe("UNKNOWN_SCHEMA_VERSION");
    }
  });

  it("parses ADR-0022 error event with retry_after_seconds", () => {
    const parser = new AgentSseParser();
    const events = parser.push(
      'event: error\ndata: {"schema_version":"1.0","code":"RATE_LIMITED","message":"Slow down","retry_after_seconds":12}\n\n',
    );
    expect(events).toEqual([
      {
        type: "error",
        data: {
          schema_version: "1.0",
          code: "RATE_LIMITED",
          message: "Slow down",
          retry_after_seconds: 12,
        },
      },
    ]);
  });
});
