import { describe, expect, it, vi } from "vitest";
import {
  ApiError,
  computeRetryDelay,
  fetchModelMetrics,
  parseRetryAfterHeader,
  shouldRetryQuery,
} from "./client";

describe("API client retry, Retry-After & W3C traceparent policy", () => {
  it("never retries 401, 403, 422, or 429", () => {
    for (const status of [401, 403, 422, 429]) {
      expect(shouldRetryQuery(0, new ApiError(status, "err"))).toBe(false);
    }
  });

  it("retries 503 once and stops after 1 retry", () => {
    expect(shouldRetryQuery(0, new ApiError(503, "unavailable"))).toBe(true);
    expect(shouldRetryQuery(1, new ApiError(503, "unavailable"))).toBe(false);
  });

  it("parses numeric Retry-After header and uses it in retry delay", () => {
    expect(parseRetryAfterHeader("15")).toBe(15);
    expect(computeRetryDelay(0, new ApiError(503, "busy", undefined, 15))).toBe(
      15_000,
    );
  });

  it("attaches a valid W3C traceparent header on outgoing requests", async () => {
    let seenTraceparent: string | null = null;
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (_url, init) => {
        const headers = new Headers(init?.headers);
        seenTraceparent = headers.get("traceparent");
        return new Response(
          JSON.stringify({ activeModelVersion: "lgbm-oof-sigmoid-v2" }),
          {
            status: 200,
            headers: { "Content-Type": "application/json" },
          },
        );
      });
    try {
      await fetchModelMetrics();
      expect(seenTraceparent).toMatch(/^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/);
    } finally {
      fetchSpy.mockRestore();
    }
  });
});
