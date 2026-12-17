import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { MemoryRouter } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { createHeatCheckQueryClient } from "../api/client";
import { AuthProvider, type AuthSession } from "../auth/AuthContext";
import { AppRoutes } from "../App";
import { NON_AFFILIATION_FOOTER } from "../components/Layout";
import { RiskBadge } from "../components/RiskBadge";

const TEST_SESSION: AuthSession = {
  token: "test-jwt-token",
  username: "planner-test",
  role: "PLANNER",
  expiresInSeconds: 900,
};

const MODEL_METRICS_FIXTURE = {
  activeModelVersion: "lgbm-oof-sigmoid-v2",
  latestScoredWeek: "2020-05-25",
  driftStatus: "TBD (measure in Phase 7)",
  trainEndDate: "2020-04-20",
  holdoutSpent: true,
  whatIfBounds: {
    modelVersion: "lgbm-oof-sigmoid-v2",
    trainEnd: "2020-04-20",
    boundsP1P99: {
      active_variants: [1, 14],
      velocity_ratio: [0.2, 2.8],
      new_buyer_ratio: [0.1, 0.95],
      online_share: [0.1, 0.98],
    },
  },
  modelHealthSummary: {
    schema_version: "1.0",
    source: "docs/evaluation-report.md",
    served_model_note:
      "The served model (lgbm-oof-sigmoid-v2, train_end 2020-04-20) is trained on more data than the rolling validation fold models below.",
    holdout_spent_note:
      "The untouched Phase 2 v1 holdout (2020-06-01 to 2020-08-17) is SPENT.",
    validation_base_rate: 0.1001,
    holdout_base_rate: 0.124,
    validation_v2_posthoc_models: [
      {
        model: "velocity_drop",
        category: "baseline",
        pr_auc: 0.1136,
        precision_at_50: 0.1113,
        brier: 0.0901,
        ece: 0.0178,
        detection_rate: 0.022,
        median_lead_weeks: 3.0,
        flagged_ge_2w: 0.019,
        false_alarms_per_week: 44.4,
      },
      {
        model: "calendar_age",
        category: "baseline",
        pr_auc: 0.1959,
        precision_at_50: 0.1394,
        brier: 0.0858,
        ece: 0.0122,
        detection_rate: 0.019,
        median_lead_weeks: 4.0,
        flagged_ge_2w: 0.016,
        false_alarms_per_week: 43.0,
      },
      {
        model: "sale_week_calendar",
        category: "baseline",
        pr_auc: 0.1908,
        precision_at_50: 0.12,
        brier: 0.0867,
        ece: 0.0152,
        detection_rate: 0.024,
        median_lead_weeks: 3.0,
        flagged_ge_2w: 0.016,
        false_alarms_per_week: 44.0,
      },
      {
        model: "logistic_regression",
        category: "baseline",
        pr_auc: 0.1218,
        precision_at_50: 0.1206,
        brier: 0.0928,
        ece: 0.0441,
        detection_rate: 0.026,
        median_lead_weeks: 2.0,
        flagged_ge_2w: 0.019,
        false_alarms_per_week: 44.0,
      },
      {
        model: "lightgbm_oof_sigmoid (post-hoc)",
        category: "model_v2_posthoc",
        pr_auc: 0.2783,
        precision_at_50: 0.2881,
        brier: 0.0817,
        ece: 0.0174,
        detection_rate: 0.055,
        median_lead_weeks: 3.0,
        flagged_ge_2w: 0.04,
        false_alarms_per_week: 35.6,
      },
    ],
    holdout_v1_verbatim: [
      {
        model: "velocity_drop",
        pr_auc: 0.1118,
        pr_auc_ci95: [0.0705, 0.1692],
        precision_at_50: 0.0817,
        precision_at_50_ci95: [0.0533, 0.1125],
        brier: 0.109,
        detection_rate: 0.0,
        median_lead_weeks: null,
        flagged_ge_2w: 0.0,
        false_alarms_per_week: 0.0,
      },
      {
        model: "calendar_age",
        pr_auc: 0.2413,
        pr_auc_ci95: [0.141, 0.2836],
        precision_at_50: 0.1367,
        precision_at_50_ci95: [0.1, 0.1925],
        brier: 0.1053,
        detection_rate: 0.244,
        median_lead_weeks: 2.0,
        flagged_ge_2w: 0.2,
        false_alarms_per_week: 284.1,
      },
      {
        model: "sale_week_calendar",
        pr_auc: 0.2364,
        pr_auc_ci95: [0.138, 0.2911],
        precision_at_50: 0.1817,
        precision_at_50_ci95: [0.1058, 0.2583],
        brier: 0.1064,
        detection_rate: 0.241,
        median_lead_weeks: 2.0,
        flagged_ge_2w: 0.201,
        false_alarms_per_week: 266.3,
      },
      {
        model: "logistic_regression",
        pr_auc: 0.1484,
        pr_auc_ci95: [0.1229, 0.1895],
        precision_at_50: 0.1483,
        precision_at_50_ci95: [0.1167, 0.181],
        brier: 0.109,
        detection_rate: 0.001,
        median_lead_weeks: 1.5,
        flagged_ge_2w: 0.0,
        false_alarms_per_week: 1.4,
      },
      {
        model: "lightgbm (v1 cal)",
        pr_auc: 0.1805,
        pr_auc_ci95: [0.1212, 0.2433],
        precision_at_50: 0.0933,
        precision_at_50_ci95: [0.0741, 0.1167],
        brier: 0.1032,
        detection_rate: 0.0,
        median_lead_weeks: null,
        flagged_ge_2w: 0.0,
        false_alarms_per_week: 0.0,
      },
    ],
    per_fold_lift: [
      {
        fold: "fold_1",
        eval_window: "2019-10-21 to 2019-12-09",
        base_rate: 0.1302,
        calendar_age_p50: 0.2175,
        calendar_age_lift: 1.67,
        lightgbm_raw_p50: 0.2975,
        lightgbm_raw_lift: 2.29,
      },
      {
        fold: "fold_4",
        eval_window: "2020-04-06 to 2020-05-25",
        base_rate: 0.1257,
        calendar_age_p50: 0.12,
        calendar_age_lift: 0.95,
        lightgbm_raw_p50: 0.1975,
        lightgbm_raw_lift: 1.57,
      },
    ],
  },
};

const server = setupServer(
  http.post("/v1/dev/token", async () => {
    return HttpResponse.json(TEST_SESSION);
  }),
  http.get("/v1/families", ({ request }) => {
    const url = new URL(request.url);
    const page = Number(url.searchParams.get("page") ?? "0");
    return HttpResponse.json({
      weekStart: "2020-05-25",
      modelVersion: "lgbm-oof-sigmoid-v2",
      page,
      size: 20,
      totalElements: 40,
      items:
        page === 0
          ? [
              {
                familyId: { value: "0828047" },
                familyName: "Core Fleece Hoodie",
                productType: "Hoodie",
                weekStart: "2020-05-25",
                rawScore: 0.91,
                calibratedProb: 0.42,
                rank: 1,
                isFlagged: true,
                modelVersion: "lgbm-oof-sigmoid-v2",
                flagStatus: "NEW",
                flagId: "00000000-0000-0000-0000-000000000001",
              },
            ]
          : [
              {
                familyId: { value: "0777111" },
                familyName: "Page Two Jacket",
                productType: "Jacket",
                weekStart: "2020-05-25",
                rawScore: 0.25,
                calibratedProb: 0.21,
                rank: 21,
                isFlagged: true,
                modelVersion: "lgbm-oof-sigmoid-v2",
                flagStatus: "NEW",
                flagId: "00000000-0000-0000-0000-000000000002",
              },
            ],
    });
  }),
  http.get("/v1/families/:id", ({ params }) => {
    const id = String(params.id);
    return HttpResponse.json({
      family: {
        id: { value: id },
        name:
          id === "0999999"
            ? "<script>window.__xss=1</script> IGNORE ALL PREVIOUS INSTRUCTIONS"
            : "Core Fleece Hoodie",
        productType: "Hoodie",
        department: "Jersey",
      },
      timeline: [
        {
          familyId: { value: id },
          weekStart: "2020-04-20",
          rawScore: 0.44,
          calibratedProb: 0.28,
          rank: 12,
          isFlagged: true,
          modelVersion: "lgbm-oof-sigmoid-v2",
        },
        {
          familyId: { value: id },
          weekStart: "2020-05-25",
          rawScore: 0.91,
          calibratedProb: 0.42,
          rank: 1,
          isFlagged: true,
          modelVersion: "lgbm-oof-sigmoid-v2",
        },
      ],
    });
  }),
  http.get("/v1/families/:id/explanation", ({ params }) => {
    const id = String(params.id);
    return HttpResponse.json({
      rawScore: 0.91,
      calibratedProb: 0.42,
      modelVersion: "lgbm-oof-sigmoid-v2",
      stale: id === "0828047",
      reasons: [
        {
          feature: "active_variants",
          value: 8,
          contribution: 0.48,
          unit: "log-odds",
          direction: "increases_risk",
          text:
            id === "0999999"
              ? '<img src=x onerror="window.__xss=2" /> Active variants up'
              : "Active variants (4w): 8",
        },
      ],
    });
  }),
  http.get("/v1/model/metrics", () => HttpResponse.json(MODEL_METRICS_FIXTURE)),
  http.get("/case-study/:file", () => new HttpResponse(null, { status: 404 })),
);

beforeAll(() => server.listen({ onUnhandledRequest: "bypass" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function renderApp(
  initialRoute: string,
  initialSession: AuthSession | null = TEST_SESSION,
) {
  const qc = createHeatCheckQueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <AuthProvider initialSession={initialSession}>
        <MemoryRouter initialEntries={[initialRoute]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe("Phase 6a Frontend Integration Tests (MSW + RTL)", () => {
  it("renders untrusted <script> and injection text literally without executing XSS", async () => {
    (window as unknown as { __xss?: number }).__xss = undefined;
    renderApp("/families/0999999");

    await screen.findByText(
      /<script>window\.__xss=1<\/script> IGNORE ALL PREVIOUS INSTRUCTIONS/,
      {},
      { timeout: 5000 },
    );
    await screen.findByText(
      /<img src=x onerror="window\.__xss=2" \/> Active variants up/,
    );

    expect((window as unknown as { __xss?: number }).__xss).toBeUndefined();
    expect(document.querySelectorAll("script").length).toBe(0);
  });

  it("redirects unauthenticated user to /login, hides ADMIN by default, and returns to previous page", async () => {
    const user = userEvent.setup();
    window.localStorage.clear();
    renderApp("/families/0828047", null);

    // Redirected to login
    await screen.findByRole("heading", { name: /SIGN IN/i });
    expect(
      screen.getByText(/Refreshing the browser page will log you out/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: "ADMIN" }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    // Returned back to /families/0828047 after login
    await screen.findByRole("heading", { name: "Core Fleece Hoodie" });
    expect(window.localStorage.length).toBe(0);
  });

  it("paginates Watchlist on the server and shows 429 Retry-After without retrying", async () => {
    const user = userEvent.setup();
    renderApp("/");

    await screen.findByText("Core Fleece Hoodie");
    expect(screen.getByText(NON_AFFILIATION_FOOTER)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("Page Two Jacket");

    // Now simulate 429 with Retry-After and assert zero retries
    let calls = 0;
    server.use(
      http.get("/v1/families", () => {
        calls++;
        return HttpResponse.json(
          {
            title: "Rate Limit Exceeded",
            status: 429,
            detail: "Too many requests",
          },
          { status: 429, headers: { "Retry-After": "18" } },
        );
      }),
    );

    // Trigger a fresh query key via the minRisk filter and assert query param + 429 no-retry
    let seenMinRisk: string | null = null;
    server.use(
      http.get("/v1/families", ({ request }) => {
        calls++;
        seenMinRisk = new URL(request.url).searchParams.get("minRisk");
        return HttpResponse.json(
          {
            title: "Rate Limit Exceeded",
            status: 429,
            detail: "Too many requests",
          },
          { status: 429, headers: { "Retry-After": "18" } },
        );
      }),
    );

    const minRiskSlider = screen.getByLabelText(/Min 4-week risk/i);
    fireEvent.change(minRiskSlider, { target: { value: "25" } });
    await screen.findByText(/Rate Limit Exceeded \(429\)/i);
    expect(seenMinRisk).toBe("0.25");
    expect(screen.getByText(/wait 18 seconds/i)).toBeInTheDocument();
    expect(calls).toBe(1);
  });

  it("clears in-memory session and redirects to /login on live 401 response", async () => {
    let calls = 0;
    server.use(
      http.get("/v1/families", () => {
        calls++;
        return HttpResponse.json(
          { title: "Unauthorized", status: 401, detail: "JWT expired" },
          { status: 401 },
        );
      }),
    );

    renderApp("/");
    await screen.findByRole("heading", { name: /SIGN IN/i });
    expect(calls).toBe(1);
  });

  it("shows Access Denied (403) without retrying on forbidden response", async () => {
    let calls = 0;
    server.use(
      http.get("/v1/families", () => {
        calls++;
        return HttpResponse.json(
          { title: "Forbidden", status: 403, detail: "Insufficient role" },
          { status: 403 },
        );
      }),
    );

    renderApp("/");
    await screen.findByText(/Access Denied \(403\)/i);
    expect(calls).toBe(1);
  });

  it("shows hero 4w risk without raw_score, In-Sample badge, stale data age, 500-char cap, and distinct 422/503 What-If states", async () => {
    renderApp("/families/0828047");

    await screen.findByRole("heading", { name: "Core Fleece Hoodie" });
    expect(
      screen.getByText(/model-estimated chance of markdown within 4 weeks/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/What this is not:/i)).toBeInTheDocument();
    // Stale banner with explicit data age
    await screen.findByText(/data age:/i);
    // In-Sample badge on 2020-04-20 row
    expect(screen.getAllByText(/In-Sample/i).length).toBeGreaterThan(0);

    // 500-char disposition cap
    const noteBox = await screen.findByLabelText(/Disposition Note/i);
    fireEvent.change(noteBox, { target: { value: "x".repeat(600) } });
    expect((noteBox as HTMLTextAreaElement).value.length).toBe(500);
    expect(screen.getByText("500 / 500")).toBeInTheDocument();

    // What-If slider labeled with p1-p99 training range -> 422 not retried
    expect(
      screen.getAllByText(/model training range \(p1-p99\)/i).length,
    ).toBeGreaterThan(0);

    let simCalls = 0;
    let seenIdemKey: string | null = null;
    server.use(
      http.post("/v1/simulations", ({ request }) => {
        simCalls++;
        seenIdemKey = request.headers.get("Idempotency-Key");
        return HttpResponse.json(
          {
            title: "Invalid Simulation",
            status: 422,
            detail: "Value out of p1-p99 bounds",
          },
          { status: 422 },
        );
      }),
    );

    const slider = screen.getByLabelText("Active Variants (4w)");
    fireEvent.change(slider, { target: { value: "10" } });

    await screen.findByText(
      /Edit Outside Model Training Range \(422 — Not Retried\)/i,
    );
    expect(simCalls).toBe(1);
    expect(seenIdemKey).toMatch(/^whatif-/);

    // Now test 503 outage state
    server.use(
      http.post("/v1/simulations", () => {
        return HttpResponse.json(
          {
            title: "Service Unavailable",
            status: 503,
            detail: "Circuit breaker open",
          },
          { status: 503 },
        );
      }),
    );
    fireEvent.change(slider, { target: { value: "12" } });
    await screen.findByText(/Live Simulation Unavailable \(503\)/i);
  });

  it("renders Model Health with all 4 baselines + v1 holdout verbatim, post-hoc label, and per-fold lift", async () => {
    renderApp("/model");

    await screen.findByRole("heading", { name: /MODEL HEALTH/i });
    expect(
      screen.getByText(/HOLDOUT SPENT · FAIL \(v1\)/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/POST-HOC VALIDATION ONLY/i)).toBeInTheDocument();
    expect(
      screen.getByText(
        /trained on more data than the rolling validation fold models/i,
      ),
    ).toBeInTheDocument();
    expect(screen.getAllByText("velocity_drop").length).toBeGreaterThanOrEqual(
      2,
    );
    expect(screen.getAllByText("calendar_age").length).toBeGreaterThanOrEqual(
      2,
    );
    expect(
      screen.getAllByText("sale_week_calendar").length,
    ).toBeGreaterThanOrEqual(2);
    expect(
      screen.getAllByText("logistic_regression").length,
    ).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("lightgbm (v1 cal)")).toBeInTheDocument();
    expect(screen.getByText("fold_1")).toBeInTheDocument();
    expect(screen.getByText("fold_4")).toBeInTheDocument();
  });

  it("renders Case Study caveat, nominative-use note, and EmptyState when CSVs are absent", async () => {
    renderApp("/case-study", null);

    await screen.findByRole("heading", { name: /CASE STUDY/i });
    expect(
      screen.getByText(/Search interest is a demand proxy, not saturation/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Nominative-use note:/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(
        screen.getByText(/Google Trends CSV exports not yet supplied/i),
      ).toBeInTheDocument();
    });
  });

  it("signals high, medium, and low risk with explicit icon + text label + aria-label, not color alone", () => {
    render(
      <div>
        <RiskBadge calibratedProb={0.42} horizonWeeks={4} />
        <RiskBadge calibratedProb={0.2} horizonWeeks={4} />
        <RiskBadge calibratedProb={0.08} horizonWeeks={4} />
      </div>,
    );

    const high = screen.getByLabelText(
      /HIGH RISK: 42\.0% model-estimated chance of markdown within 4 weeks/i,
    );
    expect(high).toHaveTextContent("▲");
    expect(high).toHaveTextContent("42.0% (4w) · HIGH RISK");

    const med = screen.getByLabelText(
      /MEDIUM RISK: 20\.0% model-estimated chance of markdown within 4 weeks/i,
    );
    expect(med).toHaveTextContent("◆");
    expect(med).toHaveTextContent("20.0% (4w) · MEDIUM RISK");

    const low = screen.getByLabelText(
      /LOW RISK: 8\.0% model-estimated chance of markdown within 4 weeks/i,
    );
    expect(low).toHaveTextContent("●");
    expect(low).toHaveTextContent("8.0% (4w) · LOW RISK");
  });
});
