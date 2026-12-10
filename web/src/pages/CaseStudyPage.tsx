import { useEffect, useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { EmptyState } from "../components/States";

interface TrendsMeta {
  exportDate: string;
  region: string;
  timeRange: string;
}

interface TrendsRow {
  date: string;
  airForce1?: number;
  dunk?: number;
  jordan1?: number;
}

function parseGoogleTrendsCsv(text: string): Map<string, number> {
  const map = new Map<string, number>();
  const lines = text.split(/\r?\n/);
  for (const raw of lines) {
    const line = raw.trim();
    if (
      !line ||
      line.startsWith("Category:") ||
      line.startsWith("Week") ||
      line.startsWith("Month")
    ) {
      continue;
    }
    const parts = line.split(",");
    if (parts.length < 2) continue;
    const date = parts[0].trim();
    if (!/^\d{4}-\d{2}/.test(date)) continue;
    const valStr = parts[1].trim();
    const num = valStr === "<1" ? 0.5 : Number(valStr);
    if (Number.isFinite(num)) {
      map.set(date, num);
    }
  }
  return map;
}

/**
 * Qualitative Case Study page for Air Force 1, Dunk, and Jordan 1 Google Trends CSVs.
 * Owner supplies the three static CSV exports under web/public/case-study/.
 * Until supplied, displays an honest EmptyState with zero fabricated curves.
 */
export function CaseStudyPage() {
  const [rows, setRows] = useState<TrendsRow[]>([]);
  const [meta, setMeta] = useState<TrendsMeta | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let active = true;
    async function loadCsvs() {
      try {
        const [af1Res, dunkRes, j1Res, metaRes] = await Promise.all([
          fetch("/case-study/air-force-1.csv"),
          fetch("/case-study/dunk.csv"),
          fetch("/case-study/jordan-1.csv"),
          fetch("/case-study/metadata.json"),
        ]);
        if (!af1Res.ok || !dunkRes.ok || !j1Res.ok) {
          if (active) setLoaded(true);
          return;
        }
        const [af1Text, dunkText, j1Text] = await Promise.all([
          af1Res.text(),
          dunkRes.text(),
          j1Res.text(),
        ]);
        // Guard against SPA index.html fallback returning 200 HTML
        if (af1Text.trimStart().startsWith("<")) {
          if (active) setLoaded(true);
          return;
        }
        const af1 = parseGoogleTrendsCsv(af1Text);
        const dunk = parseGoogleTrendsCsv(dunkText);
        const j1 = parseGoogleTrendsCsv(j1Text);
        const dates = Array.from(
          new Set([...af1.keys(), ...dunk.keys(), ...j1.keys()]),
        ).sort();
        const merged: TrendsRow[] = dates.map((date) => ({
          date,
          airForce1: af1.get(date),
          dunk: dunk.get(date),
          jordan1: j1.get(date),
        }));
        if (active) {
          setRows(merged);
          if (metaRes.ok) {
            try {
              setMeta((await metaRes.json()) as TrendsMeta);
            } catch {
              // ignore optional metadata parse error
            }
          }
          setLoaded(true);
        }
      } catch {
        if (active) setLoaded(true);
      }
    }
    void loadCsvs();
    return () => {
      active = false;
    };
  }, []);

  return (
    <div>
      <p className="eyebrow">Qualitative Franchise Interest Context</p>
      <h1 className="display-title">CASE STUDY</h1>

      <div className="banner banner--warn" style={{ marginTop: "16px" }}>
        <strong>Caveat:</strong> Search interest is a demand proxy, not
        saturation. Illustrative only. HeatCheck&apos;s predictive model is
        trained and evaluated solely on public H&amp;M fashion transaction data,
        not sneaker sales or inventory.
      </div>

      <div className="banner" style={{ marginBottom: "24px" }}>
        <strong>Nominative-use note:</strong> Product franchise names (Air Force
        1, Dunk, Jordan 1) are referenced solely in a nominative, analytical
        context to illustrate publicly reported franchise lifecycle dynamics. No
        Nike trademarks, logos, imagery, or proprietary data are used.
      </div>

      <div className="grid-metrics">
        <div className="card">
          <p className="eyebrow">Export Date</p>
          <div style={{ fontWeight: 600, fontSize: "16px", marginTop: "4px" }}>
            {meta?.exportDate ?? "Pending owner CSV export"}
          </div>
        </div>
        <div className="card">
          <p className="eyebrow">Region</p>
          <div style={{ fontWeight: 600, fontSize: "16px", marginTop: "4px" }}>
            {meta?.region ?? "Pending owner CSV export"}
          </div>
        </div>
        <div className="card">
          <p className="eyebrow">Time Range</p>
          <div style={{ fontWeight: 600, fontSize: "16px", marginTop: "4px" }}>
            {meta?.timeRange ?? "Pending owner CSV export"}
          </div>
        </div>
      </div>

      {!loaded ? null : rows.length === 0 ? (
        <EmptyState
          title="Google Trends CSV exports not yet supplied"
          description="Drop the owner-exported CSVs (air-force-1.csv, dunk.csv, jordan-1.csv, and optional metadata.json) into web/public/case-study/ to render the qualitative demand-interest curves. No unofficial scrapers or fabricated curves are used."
        />
      ) : (
        <div className="card">
          <p className="eyebrow">
            Google Trends Relative Search Interest (0–100)
          </p>
          <h2 style={{ margin: "0 0 16px", fontSize: "18px" }}>
            Air Force 1 vs. Dunk vs. Jordan 1
          </h2>
          <div
            style={{ width: "100%", height: 320 }}
            aria-label="Google Trends comparison chart"
          >
            <ResponsiveContainer width="100%" height="100%">
              <LineChart
                data={rows}
                margin={{ top: 10, right: 20, left: 0, bottom: 10 }}
              >
                <CartesianGrid stroke="#E5E5E5" strokeDasharray="3 3" />
                <XAxis dataKey="date" tick={{ fontSize: 12 }} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Legend />
                <Line
                  type="monotone"
                  dataKey="airForce1"
                  name="Air Force 1"
                  stroke="#111111"
                  strokeWidth={2}
                  dot={false}
                />
                <Line
                  type="monotone"
                  dataKey="dunk"
                  name="Dunk"
                  stroke="#FE0000"
                  strokeWidth={2}
                  dot={false}
                />
                <Line
                  type="monotone"
                  dataKey="jordan1"
                  name="Jordan 1"
                  stroke="#007D48"
                  strokeWidth={2}
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </div>
  );
}
