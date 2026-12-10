import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  fetchExplanation,
  fetchFamilyDetail,
  fetchModelMetrics,
  fetchWatchlist,
  updateFlag,
} from "../api/client";
import {
  extractFamilyId,
  isInSampleWeek,
  type UpdateFlagRequest,
} from "../api/types";
import { PillButton } from "../components/PillButton";
import { RiskBadge } from "../components/RiskBadge";
import { RiskTimeline } from "../components/RiskTimeline";
import { ShapWaterfall } from "../components/ShapWaterfall";
import { ErrorState, Skeleton } from "../components/States";
import { WhatIfPanel } from "../components/WhatIfPanel";

const MAX_NOTE_LENGTH = 500;

function formatDataAge(
  weekStart: string | undefined,
  latestWeek: string | undefined,
): string {
  if (!weekStart) return "unknown age";
  const refDate = latestWeek ? Date.parse(latestWeek) : Date.now();
  const weekDate = Date.parse(weekStart);
  if (Number.isNaN(refDate) || Number.isNaN(weekDate))
    return `from week ${weekStart}`;
  const diffDays = Math.max(
    0,
    Math.round((refDate - weekDate) / (1000 * 60 * 60 * 24)),
  );
  if (diffDays === 0) return `0 days behind latest scored week (${weekStart})`;
  if (diffDays % 7 === 0) {
    const weeks = diffDays / 7;
    return `${weeks} week${weeks === 1 ? "" : "s"} old (snapshot from ${weekStart})`;
  }
  return `${diffDays} days old (snapshot from ${weekStart})`;
}

export function FamilyDetailPage() {
  const { id = "" } = useParams();
  const queryClient = useQueryClient();

  const detailQuery = useQuery({
    queryKey: ["family-detail", id],
    queryFn: () => fetchFamilyDetail(id),
    enabled: Boolean(id),
  });

  const timeline = detailQuery.data?.timeline ?? [];
  const latestScore = [...timeline].sort((a, b) =>
    (b.weekStart ?? "").localeCompare(a.weekStart ?? ""),
  )[0];

  const [selectedWeek, setSelectedWeek] = useState<string | undefined>(
    undefined,
  );

  useEffect(() => {
    if (!selectedWeek && latestScore?.weekStart) {
      setSelectedWeek(latestScore.weekStart);
    }
  }, [latestScore?.weekStart, selectedWeek]);

  const activeWeek = selectedWeek ?? latestScore?.weekStart;
  const activeScore =
    timeline.find((s) => s.weekStart === activeWeek) ?? latestScore;

  const explanationQuery = useQuery({
    queryKey: ["family-explanation", id, activeWeek],
    queryFn: () => fetchExplanation(id, activeWeek),
    enabled: Boolean(id && activeWeek),
  });

  const metricsQuery = useQuery({
    queryKey: ["model-metrics"],
    queryFn: fetchModelMetrics,
  });

  // Look up active flagId for disposition controls if present on latest watchlist
  const flagLookupQuery = useQuery({
    queryKey: ["family-flag-lookup", id],
    queryFn: async () => {
      const page = await fetchWatchlist({ page: 0, size: 100 });
      return (
        (page.items ?? []).find(
          (row) => extractFamilyId(row.familyId) === id,
        ) ?? null
      );
    },
    enabled: Boolean(id),
  });

  const [dispStatus, setDispStatus] =
    useState<UpdateFlagRequest["status"]>("ACKNOWLEDGED");
  const [dispNote, setDispNote] = useState("");
  const [dispSaved, setDispSaved] = useState<string | null>(null);

  const flagMutation = useMutation({
    mutationFn: (payload: { flagId: string; req: UpdateFlagRequest }) =>
      updateFlag(payload.flagId, payload.req),
    onSuccess: (updated) => {
      setDispSaved(`Saved disposition: ${updated.status ?? dispStatus}`);
      void queryClient.invalidateQueries({
        queryKey: ["family-flag-lookup", id],
      });
      void queryClient.invalidateQueries({ queryKey: ["watchlist"] });
    },
  });

  const handleDispositionSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const flagId = flagLookupQuery.data?.flagId;
    if (!flagId) return;
    setDispSaved(null);
    flagMutation.mutate({
      flagId,
      req: { status: dispStatus, note: dispNote.slice(0, MAX_NOTE_LENGTH) },
    });
  };

  if (detailQuery.isLoading) {
    return <Skeleton rows={10} />;
  }
  if (detailQuery.error) {
    return (
      <ErrorState
        error={detailQuery.error}
        onRetry={() => void detailQuery.refetch()}
      />
    );
  }

  const family = detailQuery.data?.family;
  const familyName = family?.name ?? id;
  const heroProb =
    activeScore?.calibratedProb ?? explanationQuery.data?.calibratedProb ?? 0;

  return (
    <div>
      <div style={{ marginBottom: "16px" }}>
        <Link to="/" style={{ fontSize: "13px", color: "var(--mute)" }}>
          &larr; Back to Watchlist
        </Link>
      </div>

      {/* Hero Header — raw_score intentionally omitted from hero */}
      <div
        className="card"
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "flex-start",
          gap: "24px",
          flexWrap: "wrap",
          marginBottom: "24px",
        }}
      >
        <div style={{ flex: "1 1 320px" }}>
          <p className="eyebrow">
            Product Family <span className="mono">{id}</span> ·{" "}
            {family?.productType ?? "Unknown Type"}
            {family?.department ? ` · ${family.department}` : ""}
          </p>
          <h1
            className="display-title"
            style={{ fontSize: "clamp(2rem, 4.5vw, 3.5rem)" }}
          >
            {familyName}
          </h1>
          <div
            style={{
              display: "flex",
              gap: "8px",
              flexWrap: "wrap",
              marginTop: "12px",
            }}
          >
            <RiskBadge calibratedProb={heroProb} horizonWeeks={4} />
            {activeScore?.rank ? (
              <span className="badge">Weekly Rank #{activeScore.rank}</span>
            ) : null}
            {isInSampleWeek(activeWeek) ? (
              <span className="badge badge--insample">
                In-Sample (&le; 2020-04-20)
              </span>
            ) : null}
          </div>
        </div>

        <div style={{ minWidth: "260px", maxWidth: "360px" }}>
          <p className="eyebrow">4-Week Markdown Risk ({activeWeek ?? "—"})</p>
          <div
            className="display-number"
            style={{
              fontSize: "4rem",
              color: heroProb >= 0.3 ? "var(--sale)" : "var(--ink)",
            }}
          >
            {(heroProb * 100).toFixed(1)}%
          </div>
          <p style={{ margin: "6px 0 4px", fontSize: "14px", fontWeight: 600 }}>
            model-estimated chance of markdown within 4 weeks
          </p>
          <p style={{ margin: 0, fontSize: "12px", color: "var(--mute)" }}>
            <strong>What this is not:</strong> not a guaranteed discount, not a
            causal estimate, and not an inventory count (public H&amp;M data has
            no stock levels).
          </p>
        </div>
      </div>

      {/* Stale data banner with explicit data age */}
      {explanationQuery.data?.stale ? (
        <div className="banner banner--warn" role="alert">
          <strong>Degraded / Stale Explanation:</strong> Live inference is
          temporarily unavailable. Showing stored explanation —{" "}
          <strong>
            data age:{" "}
            {formatDataAge(activeWeek, metricsQuery.data?.latestScoredWeek)}
          </strong>
          .
        </div>
      ) : null}

      <div style={{ display: "grid", gap: "24px" }}>
        <RiskTimeline
          timeline={timeline}
          selectedWeek={activeWeek}
          onSelectWeek={(w) => setSelectedWeek(w)}
        />

        <div className="grid-2">
          <div>
            {explanationQuery.isLoading ? (
              <Skeleton rows={5} />
            ) : explanationQuery.error ? (
              <ErrorState
                error={explanationQuery.error}
                onRetry={() => void explanationQuery.refetch()}
              />
            ) : (
              <ShapWaterfall
                reasons={explanationQuery.data?.reasons ?? []}
                modelVersion={explanationQuery.data?.modelVersion}
              />
            )}
          </div>

          <div>
            {activeWeek ? (
              <WhatIfPanel
                familyId={id}
                week={activeWeek}
                bounds={metricsQuery.data?.whatIfBounds}
                reasons={explanationQuery.data?.reasons ?? []}
              />
            ) : null}
          </div>
        </div>

        {/* Flag Disposition Panel */}
        {flagLookupQuery.data?.flagId ? (
          <div className="card">
            <p className="eyebrow">Planner Flag Disposition</p>
            <h2 style={{ margin: "0 0 12px", fontSize: "18px" }}>
              Update Flag Status ({flagLookupQuery.data.flagStatus ?? "NEW"})
            </h2>
            <form
              onSubmit={handleDispositionSubmit}
              style={{ display: "grid", gap: "12px", maxWidth: "560px" }}
            >
              <div>
                <label
                  htmlFor="flag-status"
                  className="eyebrow"
                  style={{ display: "block" }}
                >
                  Status
                </label>
                <select
                  id="flag-status"
                  className="hc-select"
                  value={dispStatus}
                  onChange={(e) =>
                    setDispStatus(e.target.value as UpdateFlagRequest["status"])
                  }
                >
                  <option value="ACKNOWLEDGED">ACKNOWLEDGED</option>
                  <option value="DISMISSED">DISMISSED</option>
                  <option value="RESOLVED">RESOLVED</option>
                </select>
              </div>
              <div>
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "baseline",
                  }}
                >
                  <label htmlFor="flag-note" className="eyebrow">
                    Disposition Note
                  </label>
                  <span
                    className="mono"
                    style={{ fontSize: "12px", color: "var(--mute)" }}
                  >
                    {dispNote.length} / {MAX_NOTE_LENGTH}
                  </span>
                </div>
                <textarea
                  id="flag-note"
                  className="hc-textarea"
                  rows={3}
                  maxLength={MAX_NOTE_LENGTH}
                  style={{ width: "100%" }}
                  placeholder="Optional planner note (max 500 characters)..."
                  value={dispNote}
                  onChange={(e) =>
                    setDispNote(e.target.value.slice(0, MAX_NOTE_LENGTH))
                  }
                />
              </div>

              {flagMutation.error ? (
                <ErrorState error={flagMutation.error} />
              ) : null}
              {dispSaved ? (
                <p
                  role="status"
                  style={{
                    margin: 0,
                    color: "var(--success)",
                    fontWeight: 600,
                  }}
                >
                  {dispSaved}
                </p>
              ) : null}

              <div>
                <PillButton type="submit" disabled={flagMutation.isPending}>
                  {flagMutation.isPending ? "Saving..." : "Save Disposition"}
                </PillButton>
              </div>
            </form>
          </div>
        ) : null}
      </div>
    </div>
  );
}
