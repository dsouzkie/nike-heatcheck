import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceDot,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  isInSampleWeek,
  SERVED_MODEL_TRAIN_END,
  type WeeklyRiskScore,
} from "../api/types";

export interface RiskTimelineProps {
  timeline: WeeklyRiskScore[];
  selectedWeek?: string;
  onSelectWeek?: (week: string) => void;
}

export function RiskTimeline({
  timeline,
  selectedWeek,
  onSelectWeek,
}: RiskTimelineProps) {
  const ordered = [...timeline].sort((a, b) =>
    (a.weekStart ?? "").localeCompare(b.weekStart ?? ""),
  );

  const chartData = ordered.map((row) => ({
    week: row.weekStart ?? "",
    probPct: Number(((row.calibratedProb ?? 0) * 100).toFixed(1)),
    rank: row.rank ?? 0,
    isFlagged: Boolean(row.isFlagged),
    inSample: isInSampleWeek(row.weekStart),
  }));

  if (chartData.length === 0) {
    return (
      <div className="card card--subtle">
        <p style={{ margin: 0, color: "var(--mute)" }}>
          No weekly scores available.
        </p>
      </div>
    );
  }

  return (
    <div className="card">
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
          <p className="eyebrow">6-Week Risk Timeline (4-Week Horizon)</p>
          <h2 style={{ margin: 0, fontSize: "18px" }}>
            Calibrated Markdown-Onset Probability by Week
          </h2>
        </div>
        <span className="badge badge--insample">
          In-Sample cutoff: &le; {SERVED_MODEL_TRAIN_END}
        </span>
      </div>

      <p style={{ margin: "0 0 16px", fontSize: "13px", color: "var(--mute)" }}>
        Showing the {chartData.length} backfilled scored weeks served by
        core-api. Weeks on or before {SERVED_MODEL_TRAIN_END} fall inside the
        serving model&apos;s training window (in-sample). Red markers indicate
        Top-50 flagged weeks.
      </p>

      <div
        style={{ width: "100%", height: 240 }}
        aria-label="Weekly markdown risk chart"
      >
        <ResponsiveContainer width="100%" height="100%">
          <LineChart
            data={chartData}
            margin={{ top: 12, right: 20, left: 0, bottom: 8 }}
          >
            <CartesianGrid stroke="#E5E5E5" strokeDasharray="3 3" />
            <XAxis dataKey="week" tick={{ fontSize: 12, fill: "#111111" }} />
            <YAxis
              domain={[0, 100]}
              tickFormatter={(v: number) => `${v}%`}
              tick={{ fontSize: 12, fill: "#111111" }}
            />
            <Tooltip
              formatter={(value: unknown) => [
                `${String(value)}%`,
                "4w Markdown Risk",
              ]}
            />
            <Line
              type="monotone"
              dataKey="probPct"
              stroke="#111111"
              strokeWidth={2.5}
              dot={{ r: 4, fill: "#111111" }}
              activeDot={{ r: 6 }}
            />
            {chartData
              .filter((d) => d.isFlagged)
              .map((d) => (
                <ReferenceDot
                  key={`flag-${d.week}`}
                  x={d.week}
                  y={d.probPct}
                  r={6}
                  fill="#FE0000"
                  stroke="#FFFFFF"
                  strokeWidth={2}
                />
              ))}
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div
        className="table-wrap"
        style={{ marginTop: "16px" }}
        tabIndex={0}
        role="region"
        aria-label="Weekly markdown risk table"
      >
        <table className="hc-table">
          <thead>
            <tr>
              <th>Week</th>
              <th className="num">4w Risk</th>
              <th className="num">Weekly Rank</th>
              <th>Status</th>
              <th>Sample Window</th>
            </tr>
          </thead>
          <tbody>
            {chartData.map((d) => {
              const isSelected = selectedWeek === d.week;
              return (
                <tr
                  key={d.week}
                  style={{
                    background: isSelected ? "var(--surface-2)" : undefined,
                    cursor: onSelectWeek ? "pointer" : undefined,
                  }}
                  onClick={() => onSelectWeek?.(d.week)}
                >
                  <td className="mono">
                    {onSelectWeek ? (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectWeek(d.week);
                        }}
                        style={{
                          background: "none",
                          border: "none",
                          padding: 0,
                          font: "inherit",
                          fontWeight: isSelected ? 700 : 400,
                          textDecoration: isSelected ? "underline" : "none",
                          cursor: "pointer",
                        }}
                      >
                        {d.week}
                      </button>
                    ) : (
                      d.week
                    )}
                  </td>
                  <td className="num">{d.probPct.toFixed(1)}%</td>
                  <td className="num">#{d.rank}</td>
                  <td>
                    {d.isFlagged ? (
                      <span className="badge badge--high">
                        ▲ Flagged (Top-50)
                      </span>
                    ) : (
                      <span style={{ color: "var(--mute)", fontSize: "13px" }}>
                        Unflagged
                      </span>
                    )}
                  </td>
                  <td>
                    {d.inSample ? (
                      <span className="badge badge--insample">
                        In-Sample (&le; 2020-04-20)
                      </span>
                    ) : (
                      <span style={{ color: "var(--mute)", fontSize: "13px" }}>
                        Out-of-Sample
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
