# Phase 7a Walkthrough — Observability, Weekly Drift (PSI/KS), Pre-Committed SLOs & Alert Testing

## What We Built

Phase 7a lays down the production operability foundation **before** running any Phase 7b k6 load tests, JFR profiling, or chaos exercises:

### 1. Architecture Decisions Recorded (ADRs 0027–0029)
- **[ADR-0027](../adr/0027-observability-slo-and-alerting.md):** W3C `traceparent` propagation (`web` → `core-api` → `ml-service`), structured JSON logs with `trace_id`/`span_id` for Loki, strict cardinality rules (zero `family_id` labels; normalized route templates only), and **pre-committed SLOs** (`GET /v1/families` p95 `< 200 ms`; `99.5%` 30-day availability with `0.5%` error budget; `15 min` weekly batch window).
- **[ADR-0028](../adr/0028-drift-detection-and-prometheus-export.md):** Weekly PSI/KS drift detection using **fixed decile reference bins** from `week_start <= 2020-04-20`, minimum sample guard (`>= 200` finite rows), NaN missing-rate tracking, Laplace empty-bin smoothing (`epsilon = 1e-6`), and constant-feature handling. Batch drift JSON (`metrics/drift_latest.json`) is read and exported by `core-api` as Micrometer Prometheus gauges (**no Pushgateway**).
- **[ADR-0029](../adr/0029-helm-kind-and-terraform-iac.md):** Phase 7b plan for Helm/`kind` and AWS Terraform (`terraform fmt/validate`, `tflint`, `trivy config` — documented as **"IaC validated, not deployed"**).

### 2. End-to-End W3C Trace Propagation & Cardinality Controls
- **`web/src/api/client.ts`:** Generates and sends W3C `traceparent: 00-<32hex>-<16hex>-01` on outgoing API requests (tested in `web/src/api/client.test.ts`).
- **`core-api` (`TraceContextFilter.java`, `logback-spring.xml`, `HttpMlServiceAdapter.java`):** Parses incoming `traceparent`, populates SLF4J MDC `trace_id`/`span_id` for JSON console logs, echoes `X-Trace-Id`, and forwards a child `traceparent` preserving the exact same `trace_id` to `ml-service` (verified in `ObservabilityAndDriftTest.java`).
- **`ml-service` (`app.py`, `test_observability.py`):** Parses incoming `traceparent`, emits JSON access logs with `trace_id`/`span_id`, echoes `X-Trace-Id`, and exposes `/metrics` using normalized route labels (`/health`, `/score`, `/explain`, `/whatif`, `/metrics`) with **zero `family_id` labels**.

### 3. Weekly Feature & Score Drift Job (`pipelines/src/heatcheck_ml/drift.py`)
- Fixed decile reference bins computed strictly on `<= 2020-04-20` (excluding the 3 deterministic calendar columns `week_of_year_sin`, `week_of_year_cos`, `weeks_to_season_end` that trivially concentrate into one bin on any single week).
- Edge-case TDD suite (`pipelines/tests/test_drift.py`, `7/7` passing): identical distributions (`PSI ~ 0`), deliberately shifted dataset (`CRITICAL`, explicitly proving **wiring only, not threshold validity**), empty-bin smoothing (no `inf`/`NaN`), constant feature (identical vs shifted), NaN missing-rate tracking, below-200 sample guard (`INSUFFICIENT_SAMPLES`), and reference JSON round-trip.
- Real measured result across the 5 post-cutoff H&M weeks (`2020-04-27`–`2020-05-25`, committed in [metrics/drift_latest.json](../../metrics/drift_latest.json)):
  - Latest week (`2020-05-25`): `status = CRITICAL`, `max_psi = 10.3485` (`units_w`), `score_psi = 2.5589` (`ks = 0.6668`), reflecting genuine May 2020 COVID + pre-summer regime shift.
- `core-api` (`DriftMetricsExporter.java` + `HeatCheckController.java`) exports `heatcheck_drift_max_psi`, `heatcheck_drift_score_psi`, `heatcheck_drift_status_code`, and bounded `feature` gauges on `/actuator/prometheus`, and returns the real `driftStatus` on `GET /v1/model/metrics`.

### 4. Prometheus Alerts (`promtool test rules` in CI), Grafana Dashboards & Runbook
- [deploy/observability/alerts.yml](../../deploy/observability/alerts.yml) & [alerts.test.yml](../../deploy/observability/alerts.test.yml): Unit-tested via `promtool check rules` and `promtool test rules` in GitHub Actions CI (`observability` job).
- Committed Grafana JSON dashboards: [service-health.json](../../deploy/observability/grafana/dashboards/service-health.json), [ml-health.json](../../deploy/observability/grafana/dashboards/ml-health.json), and [agent-quality.json](../../deploy/observability/grafana/dashboards/agent-quality.json) (agent panels & `AgentLlmFailureRateHigh` explicitly marked **`pending live results`**).
- [docs/runbook.md](../runbook.md) updated with symptoms, diagnosis, and rollback procedures for all 7 operational alert classes.

### 5. Lighthouse 6c Follow-Up
- Fixed the two `96` accessibility scores on Family Detail and Model Health (`scrollable-region-focusable` on `.table-wrap`) by adding `tabIndex={0}`, `role="region"`, and `aria-label`.
- Documented the open Watchlist post-login TBT (`352 ms`) honestly in [docs/accessibility.md](../accessibility.md).
