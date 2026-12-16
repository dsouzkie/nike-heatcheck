# Architecture Decision Records (ADRs)

HeatCheck records every non-trivial architectural, modeling, security, and operational choice as an immutable ADR. All 29 ADRs below were audited in Phase 8.

## Platform & Core Architecture

| ADR | Title | Status |
|---|---|---|
| [ADR-0001](0001-java-core-and-python-ml-split.md) | Java 21 / Spring Boot Core Platform with Thin Python ML Service | Accepted |
| [ADR-0002](0002-monorepo-and-hexagonal-boundaries.md) | Monorepo Layout and Hexagonal Boundaries in Core API | Accepted |
| [ADR-0003](0003-redpanda-kafka-and-delivery-semantics.md) | Redpanda (Kafka-Compatible Broker) and At-Least-Once Idempotent Delivery | Accepted |
| [ADR-0004](0004-postgres-now-dynamodb-later.md) | PostgreSQL Now, DynamoDB Access Pattern Modeled for Scale | Accepted |
| [ADR-0007](0007-dvc-for-data-tracking.md) | DVC for Data and Pipeline Stage Tracking | Accepted |

## Data, Labeling & Modeling

| ADR | Title | Status |
|---|---|---|
| [ADR-0005](0005-lightgbm-and-mlflow-for-modeling.md) | LightGBM and MLflow for Tabular Markdown-Onset Modeling | Accepted |
| [ADR-0008](0008-label-definition-and-thresholds.md) | Market-Adjusted, Channel-Controlled Markdown-Onset Label & Anti-Leakage Peer Rule | Accepted (Amended in Phase 1 review) |
| [ADR-0009](0009-covid-shock-handling.md) | Handling the 2020-03-02 COVID-19 Demand Shock in Backtesting & Drift Monitoring | Accepted (Validated in Phase 2) |
| [ADR-0010](0010-backtest-protocol-and-ci-gates.md) | Backtesting Protocol, Purged Gap (`N+1`), Calibration Slice, and CI Metric Gates | Accepted |
| [ADR-0011](0011-raw-vs-calibrated-scoring-and-top-k-flagging.md) | Dual-Score Contract (`raw_score` + `calibrated_prob`), Top-K Flagging, and Pooled OOF Calibration | Accepted (Post-hoc, holdout previously consumed) |
| [ADR-0012](0012-bootstrap-derived-ci-regression-tolerances.md) | Bootstrap-CI-Derived Regression Tolerances and `metrics/baseline.json` v2 | Accepted (Post-hoc, holdout previously consumed) |
| [ADR-0013](0013-calendar-offset-init-score-experiment.md) | Calendar-as-Offset (`init_score`) LightGBM Experiment (Post-Hoc) | Accepted (Post-hoc, holdout previously consumed) |

## ML Serving & Core API

| ADR | Title | Status |
|---|---|---|
| [ADR-0014](0014-rank-semantics-and-feature-snapshots.md) | Authoritative Weekly Ranking, Feature Snapshots, and Stateless `/score`, `/explain`, `/whatif` Contracts | Accepted |
| [ADR-0015](0015-native-lgbm-artifact-and-p1-p99-whatif-bounds.md) | Native LightGBM Artifact Format, Training Cutoff, and `p1 / p99` Counterfactual Bounds | Accepted |
| [ADR-0016](0016-ml-service-artifact-delivery-and-network-boundary.md) | `ml-service` Artifact Delivery (Volume vs. Object Store) and Internal-Only Network Boundary | Accepted |
| [ADR-0017](0017-full-weekly-scores-ingestion-vs-flag-events.md) | Full Weekly Scores Ingestion (`scores.ndjson`) vs. Actionable `FlagRaised` Kafka Events | Accepted |
| [ADR-0018](0018-jdbc-template-vs-jpa.md) | Spring `JdbcTemplate` / Data JDBC Over JPA / Hibernate in `core-api` | Accepted |
| [ADR-0019](0019-rate-limiter-lld-and-jwt-rbac.md) | Rate Limiter LLD, JWT RBAC, RFC 9457 Errors, and Simulation Idempotency | Accepted |
| [ADR-0020](0020-resilience4j-and-kafka-consumer-semantics.md) | Resilience4j Client Policies, Kafka Consumer Retry/DLT, and Redis Watchlist Caching | Accepted |

## AI Agent, Guardrails & Evals

| ADR | Title | Status |
|---|---|---|
| [ADR-0006](0006-llm-provider-abstraction.md) | LLM Provider Abstraction Behind an Application Port | Accepted |
| [ADR-0021](0021-llm-client-provider-and-hash-gated-replay.md) | `LlmClient` Abstraction, Gemini Free-Tier Provider (OpenAI-Compatible), Cost Labels & Hash-Gated Record/Replay | Accepted (Amended in Phase 5c for free-tier provider) |
| [ADR-0022](0022-agent-tools-loop-and-sse-contract.md) | Read-Only Tool Schemas, Bounded Agent Loop, Client History Policy & SSE Contract | Accepted |
| [ADR-0023](0023-grounding-verifier-disclaimers-and-injection-hygiene.md) | Numeric & Family-ID Grounding Verifier, Server-Appended Footers & Prompt-Injection Hygiene | Accepted |
| [ADR-0024](0024-agent-eval-harness-and-frozen-test-split.md) | Agent Evaluation Harness (`agent-evals/`), Claim-Level Checks & Frozen Test Split | Accepted |

## Frontend, Observability & IaC

| ADR | Title | Status |
|---|---|---|
| [ADR-0025](0025-frontend-design-tokens-and-dev-auth.md) | Frontend Design System, Server Pagination, Storybook Cut & Dev-Only Auth | Accepted |
| [ADR-0026](0026-openapi-ts-contract-and-sse-parser.md) | OpenAPI TypeScript Contract Drift Gate, SSE Parser & XSS-Safe Rendering | Accepted |
| [ADR-0027](0027-observability-slo-and-alerting.md) | Observability Stack, Trace Propagation, Cardinality Rules & Pre-Committed SLOs | Accepted |
| [ADR-0028](0028-drift-detection-and-prometheus-export.md) | Weekly Feature & Score Drift Detection (PSI/KS) and Prometheus Export Path | Accepted |
| [ADR-0029](0029-helm-kind-and-terraform-iac.md) | Local Kubernetes (Helm + `kind`) and AWS Reference Terraform (Validated, Not Deployed) | Accepted |
