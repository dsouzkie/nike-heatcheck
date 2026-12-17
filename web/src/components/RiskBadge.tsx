export interface RiskBadgeProps {
  calibratedProb: number;
  horizonWeeks?: number;
}

export function classifyRisk(prob: number): {
  level: "high" | "medium" | "low";
  label: string;
  symbol: string;
} {
  if (prob >= 0.3) {
    return { level: "high", label: "HIGH RISK", symbol: "▲" };
  }
  if (prob >= 0.15) {
    return { level: "medium", label: "MEDIUM RISK", symbol: "◆" };
  }
  return { level: "low", label: "LOW RISK", symbol: "●" };
}

/**
 * Displays calibrated 4-week markdown-onset probability paired with text + symbol
 * (WCAG 2.2 AA: color is never the sole indicator).
 */
export function RiskBadge({
  calibratedProb,
  horizonWeeks = 4,
}: RiskBadgeProps) {
  const { level, label, symbol } = classifyRisk(calibratedProb);
  const pct = (calibratedProb * 100).toFixed(1);
  return (
    <span
      className={`badge badge--${level}`}
      aria-label={`${label}: ${pct}% model-estimated chance of markdown within ${horizonWeeks} weeks`}
    >
      <span aria-hidden="true">{symbol}</span>
      <span>
        {pct}% ({horizonWeeks}w) · {label}
      </span>
    </span>
  );
}
