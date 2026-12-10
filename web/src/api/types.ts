import type { components } from "./generated";

export type WatchlistPage = components["schemas"]["WatchlistPage"];
export type WatchlistRow = components["schemas"]["WatchlistRow"];
export type FamilyDetail = components["schemas"]["FamilyDetail"];
export type WeeklyRiskScore = components["schemas"]["WeeklyRiskScore"];
export type ExplanationResult = components["schemas"]["ExplanationResult"];
export type Reason = components["schemas"]["Reason"];
export type Simulation = components["schemas"]["Simulation"];
export type SimulationRequest = components["schemas"]["SimulationRequest"];
export type FeatureEditDto = components["schemas"]["FeatureEditDto"];
export type Flag = components["schemas"]["Flag"];
export type UpdateFlagRequest = components["schemas"]["UpdateFlagRequest"];
export type WhatIfBoundsDto = components["schemas"]["WhatIfBoundsDto"];
export type ModelMetricsResponseRaw =
  components["schemas"]["ModelMetricsResponse"];

export interface ProblemDetail {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  instance?: string;
}

export interface DevTokenResponse {
  token: string;
  username: string;
  role: "PLANNER" | "ADMIN";
  expiresInSeconds: number;
}

export interface ValidationModelRow {
  model: string;
  category: string;
  pr_auc: number;
  precision_at_50: number;
  brier: number;
  ece: number;
  detection_rate: number;
  median_lead_weeks: number | null;
  flagged_ge_2w: number;
  false_alarms_per_week: number;
}

export interface HoldoutModelRow {
  model: string;
  pr_auc: number;
  pr_auc_ci95: [number, number];
  precision_at_50: number;
  precision_at_50_ci95: [number, number];
  brier: number;
  detection_rate: number;
  median_lead_weeks: number | null;
  flagged_ge_2w: number;
  false_alarms_per_week: number;
}

export interface PerFoldLiftRow {
  fold: string;
  eval_window: string;
  base_rate: number;
  calendar_age_p50: number;
  calendar_age_lift: number;
  lightgbm_raw_p50: number;
  lightgbm_raw_lift: number;
}

export interface ModelHealthSummary {
  schema_version: string;
  source: string;
  served_model_note: string;
  holdout_spent_note: string;
  validation_base_rate: number;
  holdout_base_rate: number;
  validation_v2_posthoc_models: ValidationModelRow[];
  holdout_v1_verbatim: HoldoutModelRow[];
  per_fold_lift: PerFoldLiftRow[];
}

export interface ModelMetricsResponse extends Omit<
  ModelMetricsResponseRaw,
  "baselineReport" | "modelHealthSummary"
> {
  baselineReport?: Record<string, unknown> | null;
  modelHealthSummary?: ModelHealthSummary | null;
}

export function extractFamilyId(
  id: string | { value?: string } | undefined | null,
): string {
  if (!id) return "";
  return typeof id === "string" ? id : (id.value ?? "");
}

/** Weeks <= 2020-04-20 are in-sample for the serving model lgbm-oof-sigmoid-v2 (ADR-0016). */
export const SERVED_MODEL_TRAIN_END = "2020-04-20";

export function isInSampleWeek(weekStart: string | undefined): boolean {
  if (!weekStart) return false;
  return weekStart <= SERVED_MODEL_TRAIN_END;
}
