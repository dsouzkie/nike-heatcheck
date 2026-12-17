import { QueryClient } from "@tanstack/react-query";
import type {
  DevTokenResponse,
  ExplanationResult,
  FamilyDetail,
  Flag,
  ModelMetricsResponse,
  ProblemDetail,
  Simulation,
  SimulationRequest,
  UpdateFlagRequest,
  WatchlistPage,
} from "./types";

const NO_RETRY_STATUSES = new Set([401, 403, 422, 429]);

export class ApiError extends Error {
  readonly status: number;
  readonly problem?: ProblemDetail;
  readonly retryAfterSeconds?: number;

  constructor(
    status: number,
    message: string,
    problem?: ProblemDetail,
    retryAfterSeconds?: number,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.problem = problem;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export function parseRetryAfterHeader(
  headerValue: string | null,
): number | undefined {
  if (!headerValue) return undefined;
  const trimmed = headerValue.trim();
  if (/^\d+$/.test(trimmed)) {
    return Number.parseInt(trimmed, 10);
  }
  const dateMs = Date.parse(trimmed);
  if (!Number.isNaN(dateMs)) {
    return Math.max(0, Math.ceil((dateMs - Date.now()) / 1000));
  }
  return undefined;
}

/**
 * TanStack Query retry predicate: never retry 401, 403, 422, or 429; retry transient errors once.
 */
export function shouldRetryQuery(
  failureCount: number,
  error: unknown,
): boolean {
  if (error instanceof ApiError && NO_RETRY_STATUSES.has(error.status)) {
    return false;
  }
  return failureCount < 1;
}

export function computeRetryDelay(
  attemptIndex: number,
  error: unknown,
): number {
  if (error instanceof ApiError && error.retryAfterSeconds !== undefined) {
    return error.retryAfterSeconds * 1000;
  }
  return Math.min(1000 * 2 ** attemptIndex, 10_000);
}

export function createHeatCheckQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: shouldRetryQuery,
        retryDelay: computeRetryDelay,
        staleTime: 30_000,
        refetchOnWindowFocus: false,
      },
      mutations: {
        retry: false,
      },
    },
  });
}

let tokenGetter: () => string | null = () => null;
let onUnauthorized: () => void = () => {};

export function configureAuthCallbacks(
  getToken: () => string | null,
  handleUnauthorized: () => void,
): void {
  tokenGetter = getToken;
  onUnauthorized = handleUnauthorized;
}

export function generateTraceparent(): string {
  const bytes = new Uint8Array(24);
  if (
    typeof crypto !== "undefined" &&
    typeof crypto.getRandomValues === "function"
  ) {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i++) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(
    "",
  );
  return `00-${hex.slice(0, 32)}-${hex.slice(32, 48)}-01`;
}

async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  options: { skipAuth?: boolean } = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json, application/problem+json");
  }
  if (!headers.has("traceparent")) {
    headers.set("traceparent", generateTraceparent());
  }
  if (!options.skipAuth) {
    const token = tokenGetter();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
  }

  const response = await fetch(path, { ...init, headers });

  if (!response.ok) {
    const retryAfterSeconds = parseRetryAfterHeader(
      response.headers.get("Retry-After"),
    );
    let problem: ProblemDetail | undefined;
    try {
      problem = (await response.json()) as ProblemDetail;
    } catch {
      // non-JSON error body
    }
    if (response.status === 401 && !options.skipAuth) {
      onUnauthorized();
    }
    const detail =
      problem?.detail ??
      problem?.title ??
      `Request failed with HTTP ${response.status}`;
    throw new ApiError(response.status, detail, problem, retryAfterSeconds);
  }

  return (await response.json()) as T;
}

export async function issueDevToken(
  username: string,
  role: "PLANNER" | "ADMIN",
): Promise<DevTokenResponse> {
  return apiFetch<DevTokenResponse>(
    "/v1/dev/token",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, role }),
    },
    { skipAuth: true },
  );
}

export async function fetchWatchlist(params: {
  week?: string;
  minRisk?: number;
  page?: number;
  size?: number;
}): Promise<WatchlistPage> {
  const qs = new URLSearchParams();
  if (params.week) qs.set("week", params.week);
  if (params.minRisk !== undefined && params.minRisk > 0) {
    qs.set("minRisk", String(params.minRisk));
  }
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiFetch<WatchlistPage>(`/v1/families${query ? `?${query}` : ""}`);
}

export async function fetchFamilyDetail(
  familyId: string,
): Promise<FamilyDetail> {
  return apiFetch<FamilyDetail>(`/v1/families/${encodeURIComponent(familyId)}`);
}

export async function fetchExplanation(
  familyId: string,
  week?: string,
): Promise<ExplanationResult> {
  const qs = week ? `?week=${encodeURIComponent(week)}` : "";
  return apiFetch<ExplanationResult>(
    `/v1/families/${encodeURIComponent(familyId)}/explanation${qs}`,
  );
}

export async function runSimulation(
  request: SimulationRequest,
  idempotencyKey: string,
  signal?: AbortSignal,
): Promise<Simulation> {
  return apiFetch<Simulation>("/v1/simulations", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(request),
    signal,
  });
}

export async function updateFlag(
  flagId: string,
  request: UpdateFlagRequest,
): Promise<Flag> {
  return apiFetch<Flag>(`/v1/flags/${encodeURIComponent(flagId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
}

export async function fetchModelMetrics(): Promise<ModelMetricsResponse> {
  return apiFetch<ModelMetricsResponse>("/v1/model/metrics");
}
