import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, runSimulation } from "../api/client";
import type { Reason, Simulation, WhatIfBoundsDto } from "../api/types";
import { PillButton } from "./PillButton";

const DEFAULT_EDITABLE_FEATURES: Array<{
  key: string;
  label: string;
  step: number;
}> = [
  { key: "active_variants", label: "Active Variants (4w)", step: 1 },
  { key: "velocity_ratio", label: "Velocity Ratio (4w / prev 4w)", step: 0.05 },
  { key: "new_buyer_ratio", label: "New Buyer Ratio", step: 0.02 },
  { key: "online_share", label: "Online Sales Share", step: 0.02 },
];

function createIdempotencyKey(): string {
  if (
    typeof crypto !== "undefined" &&
    typeof crypto.randomUUID === "function"
  ) {
    return `whatif-${crypto.randomUUID()}`;
  }
  return `whatif-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export interface WhatIfPanelProps {
  familyId: string;
  week: string;
  bounds?: WhatIfBoundsDto | null;
  reasons?: Reason[];
  debounceMs?: number;
}

/**
 * Counterfactual sensitivity simulator (POST /v1/simulations).
 * - Slider bounds come strictly from GET /v1/model/metrics whatIfBounds (p1-p99).
 * - Debounces slider edits, aborts in-flight requests, and generates a fresh Idempotency-Key
 *   for each distinct edit set.
 * - Renders distinct 422 (out-of-bounds, no retry) vs 503 (ml-service outage) states.
 */
export function WhatIfPanel({
  familyId,
  week,
  bounds,
  reasons = [],
  debounceMs = 300,
}: WhatIfPanelProps) {
  const boundsMap = useMemo(
    () => bounds?.boundsP1P99 ?? {},
    [bounds?.boundsP1P99],
  );
  const features = useMemo(
    () =>
      DEFAULT_EDITABLE_FEATURES.filter((f) => {
        const range = boundsMap[f.key];
        return Array.isArray(range) && range.length === 2;
      }),
    [boundsMap],
  );

  const initialValues = useMemo(() => {
    const map: Record<string, number> = {};
    for (const f of features) {
      const [min, max] = boundsMap[f.key];
      const fromReason = reasons.find((r) => r.feature === f.key)?.value;
      const start =
        fromReason !== undefined && Number.isFinite(fromReason)
          ? Math.min(max, Math.max(min, fromReason))
          : Number(((min + max) / 2).toFixed(2));
      map[f.key] = start;
    }
    return map;
  }, [features, boundsMap, reasons]);

  const [values, setValues] = useState<Record<string, number>>(initialValues);
  const [dirtyFeatures, setDirtyFeatures] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<Simulation | null>(null);
  const [error, setError] = useState<ApiError | Error | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setValues(initialValues);
    setDirtyFeatures(new Set());
    setResult(null);
    setError(null);
  }, [familyId, week, initialValues]);

  useEffect(() => {
    if (dirtyFeatures.size === 0) {
      return;
    }

    const edits = Array.from(dirtyFeatures).map((feature) => ({
      feature,
      mode: "set",
      value: values[feature],
    }));

    const timer = window.setTimeout(async () => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setLoading(true);
      setError(null);
      const idempotencyKey = createIdempotencyKey();

      try {
        const sim = await runSimulation(
          { familyId, week, edits },
          idempotencyKey,
          controller.signal,
        );
        if (!controller.signal.aborted) {
          setResult(sim);
        }
      } catch (err) {
        if (controller.signal.aborted) {
          return;
        }
        setResult(null);
        setError(err instanceof Error ? err : new Error("Simulation failed"));
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }, debounceMs);

    return () => {
      window.clearTimeout(timer);
    };
  }, [dirtyFeatures, values, familyId, week, debounceMs]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const handleSliderChange = (feature: string, nextValue: number) => {
    setValues((prev) => ({ ...prev, [feature]: nextValue }));
    setDirtyFeatures((prev) => {
      const copy = new Set(prev);
      copy.add(feature);
      return copy;
    });
  };

  const handleReset = () => {
    abortRef.current?.abort();
    setValues(initialValues);
    setDirtyFeatures(new Set());
    setResult(null);
    setError(null);
    setLoading(false);
  };

  if (features.length === 0) {
    return (
      <div className="card card--subtle">
        <p className="eyebrow">What-If Simulator</p>
        <p style={{ margin: 0, color: "var(--mute)", fontSize: "14px" }}>
          Slider bounds unavailable from /v1/model/metrics.
        </p>
      </div>
    );
  }

  const baseProb = result?.baselineCalibratedProb;
  const cfProb = result?.counterfactualCalibratedProb;
  const deltaPp =
    baseProb !== undefined && cfProb !== undefined
      ? (cfProb - baseProb) * 100
      : null;

  return (
    <div className="card">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          gap: "12px",
          flexWrap: "wrap",
          marginBottom: "8px",
        }}
      >
        <div>
          <p className="eyebrow">What-If Counterfactual Simulator</p>
          <h2 style={{ margin: 0, fontSize: "18px" }}>
            Test Feature Sensitivity ({week})
          </h2>
        </div>
        <PillButton
          variant="secondary"
          size="sm"
          onClick={handleReset}
          disabled={dirtyFeatures.size === 0 && !result && !error}
        >
          Reset
        </PillButton>
      </div>

      <div className="banner banner--warn" style={{ marginTop: "8px" }}>
        <strong>Model sensitivity analysis, not causal effect.</strong> Sliders
        are constrained to the <strong>model training range (p1-p99)</strong>
        {bounds?.modelVersion ? (
          <>
            {" "}
            for <span className="mono">{bounds.modelVersion}</span>
          </>
        ) : null}
        .
      </div>

      <div
        style={{
          display: "flex",
          flexDirection: "column",
          gap: "16px",
          marginTop: "16px",
        }}
      >
        {features.map((f) => {
          const [min, max] = boundsMap[f.key];
          const val = values[f.key] ?? min;
          return (
            <div key={f.key}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  fontSize: "13px",
                  marginBottom: "4px",
                }}
              >
                <label htmlFor={`whatif-${f.key}`} style={{ fontWeight: 600 }}>
                  {f.label}
                </label>
                <span className="mono">
                  {val.toFixed(f.step >= 1 ? 0 : 2)}{" "}
                  <span style={{ color: "var(--mute)" }}>
                    (model training range (p1-p99): {min.toFixed(2)} –{" "}
                    {max.toFixed(2)})
                  </span>
                </span>
              </div>
              <div
                style={{ display: "flex", gap: "12px", alignItems: "center" }}
              >
                <input
                  id={`whatif-${f.key}`}
                  type="range"
                  min={min}
                  max={max}
                  step={f.step}
                  value={Math.min(max, Math.max(min, val))}
                  onChange={(e) =>
                    handleSliderChange(f.key, Number(e.target.value))
                  }
                  style={{ flex: 1, accentColor: "#111111" }}
                />
                <input
                  aria-label={`${f.label} exact value`}
                  type="number"
                  step={f.step}
                  value={Number.isFinite(val) ? val : ""}
                  onChange={(e) => {
                    const parsed = Number(e.target.value);
                    if (Number.isFinite(parsed)) {
                      handleSliderChange(f.key, parsed);
                    }
                  }}
                  className="hc-input mono"
                  style={{
                    width: "88px",
                    padding: "4px 8px",
                    fontSize: "13px",
                  }}
                />
              </div>
            </div>
          );
        })}
      </div>

      {loading ? (
        <p
          style={{ marginTop: "16px", fontSize: "13px", color: "var(--mute)" }}
          role="status"
        >
          Running sensitivity simulation...
        </p>
      ) : null}

      {error ? (
        <div
          className={
            error instanceof ApiError && error.status === 422
              ? "banner banner--warn"
              : "banner banner--danger"
          }
          role="alert"
          style={{ marginTop: "16px" }}
        >
          {error instanceof ApiError && error.status === 422 ? (
            <>
              <strong>
                Edit Outside Model Training Range (422 — Not Retried)
              </strong>
              <p style={{ margin: "4px 0 0" }}>{error.message}</p>
            </>
          ) : error instanceof ApiError && error.status === 503 ? (
            <>
              <strong>Live Simulation Unavailable (503)</strong>
              <p style={{ margin: "4px 0 0" }}>
                The inference service is temporarily unavailable or its circuit
                breaker is open. Stored weekly scores remain readable.
              </p>
            </>
          ) : error instanceof ApiError && error.status === 429 ? (
            <>
              <strong>Simulation Rate Limit Exceeded (429)</strong>
              <p style={{ margin: "4px 0 0" }}>
                {error.retryAfterSeconds
                  ? `Please wait ${error.retryAfterSeconds} seconds before running another simulation.`
                  : "Please wait before running another simulation."}
              </p>
            </>
          ) : (
            <>
              <strong>Simulation Failed</strong>
              <p style={{ margin: "4px 0 0" }}>{error.message}</p>
            </>
          )}
        </div>
      ) : null}

      {result &&
      deltaPp !== null &&
      baseProb !== undefined &&
      cfProb !== undefined ? (
        <div
          className="card card--subtle"
          style={{ marginTop: "16px" }}
          role="status"
        >
          <p className="eyebrow">Counterfactual Result (4-Week Horizon)</p>
          <div
            style={{
              display: "flex",
              gap: "24px",
              flexWrap: "wrap",
              alignItems: "baseline",
              marginTop: "6px",
            }}
          >
            <div>
              <span
                style={{
                  fontSize: "12px",
                  color: "var(--mute)",
                  display: "block",
                }}
              >
                Baseline 4w Risk
              </span>
              <strong
                className="display-number"
                style={{ fontSize: "1.75rem" }}
              >
                {(baseProb * 100).toFixed(1)}%
              </strong>
            </div>
            <div>
              <span
                style={{
                  fontSize: "12px",
                  color: "var(--mute)",
                  display: "block",
                }}
              >
                Simulated 4w Risk
              </span>
              <strong
                className="display-number"
                style={{ fontSize: "1.75rem" }}
              >
                {(cfProb * 100).toFixed(1)}%
              </strong>
            </div>
            <div>
              <span
                style={{
                  fontSize: "12px",
                  color: "var(--mute)",
                  display: "block",
                }}
              >
                Delta
              </span>
              <strong
                className="display-number"
                style={{
                  fontSize: "1.75rem",
                  color: deltaPp > 0 ? "var(--sale)" : "var(--success)",
                }}
              >
                {deltaPp >= 0 ? "+" : ""}
                {deltaPp.toFixed(1)} pp
              </strong>
            </div>
          </div>
          <p
            style={{
              margin: "8px 0 0",
              fontSize: "12px",
              color: "var(--mute)",
            }}
          >
            Model: <span className="mono">{result.modelVersion}</span> ·
            Sensitivity estimate only, not causal inference.
          </p>
        </div>
      ) : null}
    </div>
  );
}
