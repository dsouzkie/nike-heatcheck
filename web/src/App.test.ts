import { describe, expect, it } from "vitest";

describe("web skeleton", () => {
  it("runs vitest cleanly", () => {
    expect("HEAT CHECK").toContain("HEAT");
  });
});
