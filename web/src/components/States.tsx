import { ApiError } from "../api/client";
import { PillButton } from "./PillButton";

export function EmptyState({
  title,
  description,
}: {
  title: string;
  description: string;
}) {
  return (
    <div className="card card--subtle" role="status">
      <p className="eyebrow">No Data</p>
      <h2 style={{ margin: "4px 0 8px", fontSize: "18px" }}>{title}</h2>
      <p style={{ margin: 0, color: "var(--mute)", fontSize: "14px" }}>
        {description}
      </p>
    </div>
  );
}

export function ErrorState({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry?: () => void;
}) {
  let heading = "Unable to load data";
  let detail =
    error instanceof Error ? error.message : "An unexpected error occurred.";
  let allowRetry = Boolean(onRetry);

  if (error instanceof ApiError) {
    if (error.status === 403) {
      heading = "Access Denied (403)";
      detail = "Your current role does not have permission for this action.";
      allowRetry = false;
    } else if (error.status === 429) {
      heading = "Rate Limit Exceeded (429)";
      detail = error.retryAfterSeconds
        ? `Too many requests. Please wait ${error.retryAfterSeconds} seconds before trying again.`
        : "Too many requests. Please wait before trying again.";
    } else if (error.status === 422) {
      heading = "Validation Error (422)";
      allowRetry = false;
    } else if (error.status === 503) {
      heading = "ML Service Temporarily Unavailable (503)";
    }
  }

  return (
    <div className="banner banner--danger" role="alert">
      <strong style={{ display: "block", marginBottom: "4px" }}>
        {heading}
      </strong>
      <p style={{ margin: "0 0 12px" }}>{detail}</p>
      {allowRetry && onRetry ? (
        <PillButton variant="secondary" size="sm" onClick={onRetry}>
          Retry
        </PillButton>
      ) : null}
    </div>
  );
}

export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          className="skeleton"
          style={{ width: i === 0 ? "45%" : i % 2 === 0 ? "100%" : "82%" }}
        />
      ))}
    </div>
  );
}
