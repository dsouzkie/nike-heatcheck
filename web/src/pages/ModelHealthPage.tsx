import { useQuery } from "@tanstack/react-query";
import { fetchModelMetrics } from "../api/client";
import { MetricTile } from "../components/MetricTile";
import { EmptyState, ErrorState, Skeleton } from "../components/States";

function fmtPct(v: number | null | undefined): string {
  if (v === null || v === undefined) return "N/A";
  return `${(v * 100).toFixed(1)}%`;
}

function fmtLead(v: number | null | undefined): string {
  if (v === null || v === undefined) return "N/A";
  return `${v.toFixed(1)}w`;
}

/**
 * Model Health page backed 100% by GET /v1/model/metrics (no client-side reordering or cherry-picking).
 * Renders all 4 baselines + v1 holdout loss verbatim, v2 post-hoc validation labeled,
 * detection rate beside lead time, per-fold lift, and served-model training scope note.
 */
export function ModelHealthPage() {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["model-metrics"],
    queryFn: fetchModelMetrics,
  });

  if (isLoading) return <Skeleton rows={10} />;
  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;

  const summary = data?.modelHealthSummary;

  return (
    <div>
      <p className="eyebrow">Backtest, Calibration &amp; Operational Health</p>
      <h1 className="display-title">MODEL HEALTH</h1>

      <div className="grid-metrics">
        <MetricTile
          label="Active Serving Model"
          value={data?.activeModelVersion ?? "—"}
          caption={`Train cutoff: ${data?.trainEndDate ?? "2020-04-20"}`}
        />
        <MetricTile
          label="Latest Scored Week"
          value={data?.latestScoredWeek ?? "—"}
          caption="4-week prediction horizon"
        />
        <MetricTile
          label="Holdout Status"
          value={data?.holdoutSpent ? "SPENT (v1)" : "OPEN"}
          caption="2020-06-01 to 2020-08-17 (frozen)"
        />
        <MetricTile
          label="Drift Monitoring"
          value={data?.driftStatus ?? "TBD (measure in Phase 7)"}
          caption="Weekly PSI / KS wired in Phase 7"
        />
      </div>

      {summary ? (
        <div style={{ display: "grid", gap: "28px" }}>
          <div className="banner banner--warn">
            <strong>Important training-scope note:</strong>{" "}
            {summary.served_model_note}
          </div>

          <div className="banner banner--sale">
            <strong>Spent Holdout Honesty Rule:</strong>{" "}
            {summary.holdout_spent_note}
          </div>

          {/* 1. Untouched v1 Holdout — Verbatim */}
          <section className="card">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "baseline",
                flexWrap: "wrap",
                gap: "8px",
                marginBottom: "12px",
              }}
            >
              <div>
                <p className="eyebrow">
                  Untouched Final Holdout v1 (2020-06-01 – 2020-08-17)
                </p>
                <h2 style={{ margin: 0, fontSize: "20px" }}>
                  v1 Holdout Loss vs. All Four Baselines (Preserved Verbatim)
                </h2>
              </div>
              <span className="badge badge--high">
                HOLDOUT SPENT · FAIL (v1)
              </span>
            </div>
            <p
              style={{
                margin: "0 0 14px",
                fontSize: "13px",
                color: "var(--mute)",
              }}
            >
              Base-rate PR-AUC: {(summary.holdout_base_rate * 100).toFixed(2)}%.
              Excludes the December winter sale. Displayed in server order
              without reordering.
            </p>
            <div
              className="table-wrap"
              tabIndex={0}
              role="region"
              aria-label="Model health metrics table"
            >
              <table className="hc-table">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th className="num">PR-AUC [95% CI]</th>
                    <th className="num">P@50 [95% CI]</th>
                    <th className="num">Brier</th>
                    <th className="num">Detection Rate</th>
                    <th className="num">Med Lead</th>
                    <th className="num">Flagged &ge;2w</th>
                    <th className="num">False Alarms/wk</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.holdout_v1_verbatim.map((row) => (
                    <tr key={row.model}>
                      <td className="mono" style={{ fontWeight: 600 }}>
                        {row.model}
                      </td>
                      <td className="num mono">
                        {row.pr_auc.toFixed(4)} [{row.pr_auc_ci95[0].toFixed(4)}
                        , {row.pr_auc_ci95[1].toFixed(4)}]
                      </td>
                      <td className="num mono">
                        {row.precision_at_50.toFixed(4)} [
                        {row.precision_at_50_ci95[0].toFixed(4)},{" "}
                        {row.precision_at_50_ci95[1].toFixed(4)}]
                      </td>
                      <td className="num mono">{row.brier.toFixed(4)}</td>
                      <td className="num mono">{fmtPct(row.detection_rate)}</td>
                      <td className="num mono">
                        {fmtLead(row.median_lead_weeks)}
                      </td>
                      <td className="num mono">{fmtPct(row.flagged_ge_2w)}</td>
                      <td className="num mono">
                        {row.false_alarms_per_week.toFixed(1)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* 2. Post-Hoc v2 Validation — All 4 Baselines + LightGBM variants */}
          <section className="card">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "baseline",
                flexWrap: "wrap",
                gap: "8px",
                marginBottom: "12px",
              }}
            >
              <div>
                <p className="eyebrow">
                  Phase 2.5 Rolling-Origin Validation (4 Folds, gap = 5w, Top-K
                  = 50)
                </p>
                <h2 style={{ margin: 0, fontSize: "20px" }}>
                  Post-Hoc v2 Validation Results (Holdout Previously Consumed)
                </h2>
              </div>
              <span className="badge badge--insample">
                POST-HOC VALIDATION ONLY
              </span>
            </div>
            <p
              style={{
                margin: "0 0 14px",
                fontSize: "13px",
                color: "var(--mute)",
              }}
            >
              Base-rate PR-AUC:{" "}
              {(summary.validation_base_rate * 100).toFixed(2)}%. Validation
              folds (2019-10-21 to 2020-05-25) contain no summer clearance
              period. Most true onsets (~94.5% under Top-50) are not flagged
              &ge; 2 weeks ahead.
            </p>
            <div
              className="table-wrap"
              tabIndex={0}
              role="region"
              aria-label="Model health metrics table"
            >
              <table className="hc-table">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th className="num">PR-AUC</th>
                    <th className="num">P@50</th>
                    <th className="num">Brier</th>
                    <th className="num">ECE</th>
                    <th className="num">Detection Rate</th>
                    <th className="num">Med Lead</th>
                    <th className="num">Flagged &ge;2w</th>
                    <th className="num">False Alarms/wk</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.validation_v2_posthoc_models.map((row) => (
                    <tr key={row.model}>
                      <td className="mono" style={{ fontWeight: 600 }}>
                        {row.model}
                      </td>
                      <td className="num mono">{row.pr_auc.toFixed(4)}</td>
                      <td className="num mono">
                        {row.precision_at_50.toFixed(4)}
                      </td>
                      <td className="num mono">{row.brier.toFixed(4)}</td>
                      <td className="num mono">{row.ece.toFixed(4)}</td>
                      <td className="num mono">{fmtPct(row.detection_rate)}</td>
                      <td className="num mono">
                        {fmtLead(row.median_lead_weeks)}
                      </td>
                      <td className="num mono">{fmtPct(row.flagged_ge_2w)}</td>
                      <td className="num mono">
                        {row.false_alarms_per_week.toFixed(1)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* 3. Per-Fold Lift */}
          <section className="card">
            <p className="eyebrow">
              Per-Fold Decay &amp; Lift (P@50 / Base Rate)
            </p>
            <h2 style={{ margin: "0 0 12px", fontSize: "20px" }}>
              Lift Across Validation Folds &amp; Holdout
            </h2>
            <div
              className="table-wrap"
              tabIndex={0}
              role="region"
              aria-label="Model health metrics table"
            >
              <table className="hc-table">
                <thead>
                  <tr>
                    <th>Fold</th>
                    <th>Eval Window</th>
                    <th className="num">Base Rate</th>
                    <th className="num">calendar_age P@50 (Lift)</th>
                    <th className="num">lightgbm_raw P@50 (Lift)</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.per_fold_lift.map((row) => (
                    <tr key={row.fold}>
                      <td className="mono" style={{ fontWeight: 600 }}>
                        {row.fold}
                      </td>
                      <td className="mono">{row.eval_window}</td>
                      <td className="num mono">{row.base_rate.toFixed(4)}</td>
                      <td className="num mono">
                        {row.calendar_age_p50.toFixed(4)} (
                        {row.calendar_age_lift.toFixed(2)}x)
                      </td>
                      <td className="num mono">
                        {row.lightgbm_raw_p50.toFixed(4)} (
                        {row.lightgbm_raw_lift.toFixed(2)}x)
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      ) : (
        <EmptyState
          title="Model health summary unavailable"
          description="Ensure metrics/model_health_summary.json is accessible to core-api."
        />
      )}
    </div>
  );
}
