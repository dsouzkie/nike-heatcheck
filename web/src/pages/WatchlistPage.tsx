import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { fetchWatchlist } from "../api/client";
import { extractFamilyId, isInSampleWeek } from "../api/types";
import { MetricTile } from "../components/MetricTile";
import { PillButton } from "../components/PillButton";
import { RiskBadge } from "../components/RiskBadge";
import { EmptyState, ErrorState, Skeleton } from "../components/States";

const PAGE_SIZE = 20;

export function WatchlistPage() {
  const [minRiskPct, setMinRiskPct] = useState(0);
  const [page, setPage] = useState(0);

  const minRisk = minRiskPct / 100;

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["watchlist", { minRisk, page, size: PAGE_SIZE }],
    queryFn: () => fetchWatchlist({ minRisk, page, size: PAGE_SIZE }),
  });

  const items = data?.items ?? [];
  const total = data?.totalElements ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const flaggedOnPage = items.filter((i) => i.isFlagged).length;

  return (
    <div>
      <p className="eyebrow">
        Weekly Markdown-Onset Triage Queue · 4-Week Horizon
      </p>
      <h1 className="display-title">HEAT CHECK</h1>
      <p style={{ maxWidth: "720px", color: "var(--mute)", marginTop: "12px" }}>
        Every risk score below is the{" "}
        <strong>model-estimated chance of markdown within 4 weeks</strong>{" "}
        (calibrated probability), sorted by weekly rank. Top-50 families per
        week are flagged for planner review.
      </p>

      <div className="grid-metrics">
        <MetricTile
          label="Latest Scored Week"
          value={data?.weekStart ?? "—"}
          caption={
            isInSampleWeek(data?.weekStart)
              ? "In-sample for served model"
              : "Out-of-sample (after 2020-04-20)"
          }
        />
        <MetricTile
          label="Matching Families"
          value={data ? total.toLocaleString() : "—"}
          caption={`Page ${page + 1} of ${totalPages} (${flaggedOnPage} Top-50 flagged on page)`}
        />
        <MetricTile
          label="Active Model"
          value={data?.modelVersion ?? "—"}
          caption="Ranking by raw margin; probability via OOF sigmoid"
        />
        <MetricTile
          label="Prediction Horizon"
          value="4 WEEKS"
          caption="Market-adjusted onset (0.85 / 0.90)"
        />
      </div>

      <div
        className="card card--subtle"
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "16px",
          flexWrap: "wrap",
          marginBottom: "20px",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "12px",
            flexWrap: "wrap",
          }}
        >
          <label
            htmlFor="min-risk-filter"
            style={{ fontSize: "14px", fontWeight: 600 }}
          >
            Min 4-week risk (calibrated probability):
          </label>
          <input
            id="min-risk-filter"
            type="range"
            min={0}
            max={60}
            step={5}
            value={minRiskPct}
            onChange={(e) => {
              setMinRiskPct(Number(e.target.value));
              setPage(0);
            }}
            style={{ width: "180px", accentColor: "#111111" }}
          />
          <span className="mono" style={{ fontWeight: 600 }}>
            &ge; {minRiskPct}%
          </span>
        </div>

        <span style={{ fontSize: "13px", color: "var(--mute)" }}>
          Sorted by weekly rank (server-paginated, {PAGE_SIZE} per page)
        </span>
      </div>

      {isLoading ? <Skeleton rows={8} /> : null}
      {error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : null}

      {!isLoading && !error && items.length === 0 ? (
        <EmptyState
          title="No families match this risk threshold"
          description="Lower the minimum 4-week risk filter to see more product families."
        />
      ) : null}

      {!isLoading && !error && items.length > 0 ? (
        <>
          <div
            className="table-wrap"
            tabIndex={0}
            role="region"
            aria-label="Watchlist product families table"
          >
            <table className="hc-table">
              <thead>
                <tr>
                  <th className="num">Rank</th>
                  <th>Family</th>
                  <th>Product Type</th>
                  <th>4-Week Markdown Risk</th>
                  <th>Flag Status</th>
                  <th>Week</th>
                </tr>
              </thead>
              <tbody>
                {items.map((row) => {
                  const famId = extractFamilyId(row.familyId);
                  return (
                    <tr key={`${famId}-${row.weekStart ?? ""}`}>
                      <td className="num mono">#{row.rank ?? "—"}</td>
                      <td>
                        <Link
                          to={`/families/${encodeURIComponent(famId)}`}
                          style={{ fontWeight: 600 }}
                        >
                          {row.familyName ?? famId}
                        </Link>
                        <div
                          className="mono"
                          style={{ fontSize: "12px", color: "var(--mute)" }}
                        >
                          {famId}
                        </div>
                      </td>
                      <td>{row.productType ?? "—"}</td>
                      <td>
                        <RiskBadge
                          calibratedProb={row.calibratedProb ?? 0}
                          horizonWeeks={4}
                        />
                      </td>
                      <td>
                        {row.isFlagged ? (
                          <span className="badge badge--high">
                            {row.flagStatus ?? "NEW"}
                          </span>
                        ) : (
                          <span
                            style={{ color: "var(--mute)", fontSize: "13px" }}
                          >
                            Watchlist
                          </span>
                        )}
                      </td>
                      <td className="mono">
                        {row.weekStart ?? "—"}
                        {isInSampleWeek(row.weekStart) ? (
                          <div>
                            <span
                              className="badge badge--insample"
                              style={{ marginTop: "4px" }}
                            >
                              In-Sample
                            </span>
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginTop: "16px",
              gap: "12px",
            }}
          >
            <span style={{ fontSize: "13px", color: "var(--mute)" }}>
              Showing page {page + 1} of {totalPages} ({total.toLocaleString()}{" "}
              families)
            </span>
            <div style={{ display: "flex", gap: "8px" }}>
              <PillButton
                variant="secondary"
                size="sm"
                disabled={page === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
              >
                Previous
              </PillButton>
              <PillButton
                variant="secondary"
                size="sm"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </PillButton>
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
