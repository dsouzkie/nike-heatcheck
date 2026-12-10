export function AboutPage() {
  const limitations = [
    {
      title: "H&M is fashion retail, not sneakers",
      detail:
        "The validated method runs on 31.79M public H&M transactions. It is not evidence that the same features or thresholds transfer directly to sneaker franchises.",
    },
    {
      title: "No inventory or stock levels exist",
      detail:
        "Because public transaction logs contain no warehouse or store stock counts, 'oversupply' is inferred indirectly from sales velocity, active variant expansion, and price dispersion.",
    },
    {
      title: "Anonymized, normalized prices",
      detail:
        "H&M prices are normalized and carry no explicit discount flag. Markdown onset is inferred via a market-adjusted like-for-like price index (<= 0.85 with <= 0.90 next-week persistence).",
    },
    {
      title: "Roughly two years of history",
      detail:
        "Seasonality is learned from approximately one repeat of each season, and spring/summer 2020 overlaps with the COVID-19 retail shock.",
    },
    {
      title: "Purchase events only",
      detail:
        "There are no page views, clicks, add-to-cart events, or search impressions in the training dataset.",
    },
    {
      title: "Non-commercial, academic license",
      detail:
        "Built strictly as an independent engineering portfolio project on public academic competition data. Not affiliated with Nike, Inc. or H&M.",
    },
    {
      title: "What-if simulator is sensitivity analysis, not causal inference",
      detail:
        "Moving a slider re-scores the trained LightGBM model at a perturbed feature vector within the p1-p99 training range. It shows model sensitivity, not the causal effect of a merchandising change.",
    },
  ];

  return (
    <div>
      <p className="eyebrow">Scope, Methodology &amp; Honesty</p>
      <h1 className="display-title">ABOUT &amp; LIMITATIONS</h1>
      <p style={{ maxWidth: "740px", color: "var(--mute)", marginTop: "12px" }}>
        HeatCheck predicts which product families are at risk of entering
        markdown within the next 4 weeks, explains each score using SHAP
        log-odds attributions, and exposes the workflow through a Java 21 /
        Spring Boot platform, a stateless Python FastAPI inference service, and
        this React dashboard.
      </p>

      <div style={{ display: "grid", gap: "16px", marginTop: "24px" }}>
        {limitations.map((item) => (
          <div key={item.title} className="card">
            <h2 style={{ margin: "0 0 6px", fontSize: "17px" }}>
              {item.title}
            </h2>
            <p style={{ margin: 0, fontSize: "14px", color: "var(--mute)" }}>
              {item.detail}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
