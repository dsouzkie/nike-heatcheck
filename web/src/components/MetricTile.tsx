export interface MetricTileProps {
  label: string;
  value: string;
  caption?: string;
}

export function MetricTile({ label, value, caption }: MetricTileProps) {
  return (
    <div className="card">
      <p className="eyebrow">{label}</p>
      <div
        className="display-number"
        style={{ fontSize: "2.25rem", marginTop: "6px" }}
      >
        {value}
      </div>
      {caption ? (
        <p
          style={{ margin: "8px 0 0", fontSize: "13px", color: "var(--mute)" }}
        >
          {caption}
        </p>
      ) : null}
    </div>
  );
}
