import fs from "node:fs";
import path from "node:path";
import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi, afterEach } from "vitest";
import { CaseStudyPage } from "../pages/CaseStudyPage";

const CASE_STUDY_DIR = path.resolve(process.cwd(), "public/case-study");

describe("CaseStudyPage with real owner-supplied Google Trends CSVs", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("commits all three weekly Google Trends CSVs and metadata.json with real rows", () => {
    const files = [
      "air-force-1.csv",
      "dunk.csv",
      "jordan-1.csv",
      "metadata.json",
    ];
    for (const file of files) {
      expect(
        fs.existsSync(path.join(CASE_STUDY_DIR, file)),
        `Missing ${file} in web/public/case-study/`,
      ).toBe(true);
    }

    const meta = JSON.parse(
      fs.readFileSync(path.join(CASE_STUDY_DIR, "metadata.json"), "utf-8"),
    ) as { exportDate: string; region: string; timeRange: string };
    expect(meta.region).toBe("Worldwide");
    expect(meta.exportDate).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(meta.timeRange).toContain("2021-12-12");

    for (const csv of ["air-force-1.csv", "dunk.csv", "jordan-1.csv"]) {
      const content = fs.readFileSync(path.join(CASE_STUDY_DIR, csv), "utf-8");
      const dataLines = content
        .split(/\r?\n/)
        .filter((l) => /^\d{4}-\d{2}-\d{2},/.test(l.trim()));
      expect(dataLines.length).toBeGreaterThanOrEqual(200);
    }
  });

  it("renders metadata, caveats, and the comparison chart from the static CSVs", async () => {
    const af1 = fs.readFileSync(
      path.join(CASE_STUDY_DIR, "air-force-1.csv"),
      "utf-8",
    );
    const dunk = fs.readFileSync(
      path.join(CASE_STUDY_DIR, "dunk.csv"),
      "utf-8",
    );
    const j1 = fs.readFileSync(
      path.join(CASE_STUDY_DIR, "jordan-1.csv"),
      "utf-8",
    );
    const meta = fs.readFileSync(
      path.join(CASE_STUDY_DIR, "metadata.json"),
      "utf-8",
    );

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        const body = url.endsWith("air-force-1.csv")
          ? af1
          : url.endsWith("dunk.csv")
            ? dunk
            : url.endsWith("jordan-1.csv")
              ? j1
              : url.endsWith("metadata.json")
                ? meta
                : "";
        return new Response(body, { status: body ? 200 : 404 });
      }),
    );

    render(<CaseStudyPage />);

    await waitFor(() => {
      expect(
        screen.getByText("Air Force 1 vs. Dunk vs. Jordan 1"),
      ).toBeInTheDocument();
    });
    expect(screen.getByText("Worldwide")).toBeInTheDocument();
    expect(
      screen.getByText(/Search interest is a demand proxy, not saturation/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/Google Trends CSV exports not yet supplied/i),
    ).not.toBeInTheDocument();
  });
});
