import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import path from "node:path";
import { fileURLToPath } from "node:url";

const CAPTURE_SCREENS = process.env.CAPTURE_SCREENS === "1";
const THIS_DIR = path.dirname(fileURLToPath(import.meta.url));
const SCREENS_DIR = path.resolve(THIS_DIR, "..", "..", "docs", "screens");

async function assertNoSeriousAxeViolations(page: Page, label: string) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();

  const blocking = results.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(
    blocking,
    `Axe serious/critical violations on ${label}: ${JSON.stringify(
      blocking.map((v) => ({
        id: v.id,
        impact: v.impact,
        help: v.help,
        nodes: v.nodes.map((n) => n.html),
      })),
      null,
      2,
    )}`,
  ).toEqual([]);
}

async function capturePair(page: Page, name: string) {
  if (!CAPTURE_SCREENS) return;
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.waitForTimeout(200);
  await page.screenshot({
    path: path.join(SCREENS_DIR, `${name}-desktop.png`),
    fullPage: true,
  });
  await page.setViewportSize({ width: 375, height: 812 });
  await page.waitForTimeout(200);
  await page.screenshot({
    path: path.join(SCREENS_DIR, `${name}-mobile-375.png`),
    fullPage: true,
  });
  await page.setViewportSize({ width: 1280, height: 800 });
}

test("full planner E2E flow + axe audit across all Phase 6a pages (including What-If 422)", async ({
  page,
}) => {
  // 1. Login page
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: /SIGN IN/i })).toBeVisible();
  await expect(
    page.getByText(/Refreshing the browser page will log you out/i),
  ).toBeVisible();
  await assertNoSeriousAxeViolations(page, "/login");
  await capturePair(page, "login");

  // Sign in via dev token
  await page.getByRole("button", { name: /Sign in/i }).click();

  // 2. Watchlist page
  await expect(
    page.getByRole("heading", { name: /HEAT CHECK/i }),
  ).toBeVisible();
  await expect(page.getByText("0828047", { exact: true })).toBeVisible();
  await expect(
    page.getByText(
      "HeatCheck is an independent portfolio project, not affiliated with Nike, Inc. Built on public H&M data for non-commercial, academic use.",
    ),
  ).toBeVisible();
  await assertNoSeriousAxeViolations(page, "/ (Watchlist)");
  await capturePair(page, "watchlist");

  // 2b. Global AgentDrawer (Phase 6b): open, verify axe WCAG 2.2 AA, close with Escape
  await page.getByRole("button", { name: /Ask Agent/i }).click();
  await expect(
    page.getByRole("dialog", { name: /HeatCheck Planner Agent/i }),
  ).toBeVisible();
  await assertNoSeriousAxeViolations(page, "AgentDrawer (open)");
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("dialog", { name: /HeatCheck Planner Agent/i }),
  ).toBeHidden();

  // Verify high-risk badge signals label + icon (not color alone) at 375px mobile width
  await page.setViewportSize({ width: 375, height: 812 });
  const highRiskBadge = page
    .locator(".badge--high")
    .filter({ hasText: "HIGH RISK" })
    .first();
  await expect(highRiskBadge).toBeVisible();
  await expect(highRiskBadge).toContainText("▲");
  await expect(highRiskBadge).toContainText("HIGH RISK");
  await page.setViewportSize({ width: 1280, height: 800 });

  // 3. Family Detail page
  await page
    .getByRole("link", { name: /0828047/i })
    .first()
    .click();
  await expect(page).toHaveURL(/\/families\/0828047/);
  await expect(
    page.getByText(/model-estimated chance of markdown within 4 weeks/i),
  ).toBeVisible();
  await expect(page.getByText(/In-Sample/i).first()).toBeVisible();
  await expect(page.getByText(/log-odds/i).first()).toBeVisible();
  await assertNoSeriousAxeViolations(page, "/families/0828047");
  await capturePair(page, "family-detail");

  // 4. What-If in-bounds simulation -> 200 OK with counterfactual result
  const exactInput = page.getByLabel("Active Variants (4w) exact value");
  await exactInput.fill("6");
  await expect(
    page.getByText(/Counterfactual Result \(4-Week Horizon\)/i),
  ).toBeVisible();
  await expect(
    page.getByText(/Sensitivity estimate only, not causal inference/i),
  ).toBeVisible();

  // 5. What-If out-of-bounds edit -> real HTTP 422 from demo-ml-stub through core-api
  await exactInput.fill("9999");
  await expect(
    page.getByText(/Edit Outside Model Training Range \(422 — Not Retried\)/i),
  ).toBeVisible();

  // 6. Model Health page
  await page.getByRole("link", { name: "Model Health" }).click();
  await expect(
    page.getByRole("heading", { name: /MODEL HEALTH/i }),
  ).toBeVisible();
  await expect(page.getByText(/HOLDOUT SPENT/i)).toBeVisible();
  await expect(page.getByText(/POST-HOC VALIDATION ONLY/i)).toBeVisible();
  await expect(page.getByText("calendar_age").first()).toBeVisible();
  await assertNoSeriousAxeViolations(page, "/model");
  await capturePair(page, "model-health");

  // 7. Case Study page
  await page.getByRole("link", { name: "Case Study" }).click();
  await expect(
    page.getByRole("heading", { name: /CASE STUDY/i }),
  ).toBeVisible();
  await expect(
    page.getByText(/Search interest is a demand proxy, not saturation/i),
  ).toBeVisible();
  await expect(
    page.getByText("Air Force 1 vs. Dunk vs. Jordan 1"),
  ).toBeVisible();
  await expect(page.getByText("Worldwide")).toBeVisible();
  await assertNoSeriousAxeViolations(page, "/case-study");
  await capturePair(page, "case-study");

  // 8. About page
  await page.getByRole("link", { name: /About & Limitations/i }).click();
  await expect(
    page.getByRole("heading", { name: /ABOUT & LIMITATIONS/i }),
  ).toBeVisible();
  await assertNoSeriousAxeViolations(page, "/about");
  await capturePair(page, "about");
});
