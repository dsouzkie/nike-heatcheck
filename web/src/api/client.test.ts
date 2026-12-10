import { describe, expect, it } from "vitest";
import {
  ApiError,
  computeRetryDelay,
  parseRetryAfterHeader,
  shouldRetryQuery,
} from "./client";

describe("API client retry & Retry-After policy", () => {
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
});
