# ADR-0001: Java 21 / Spring Boot Core Platform with Thin Python ML Service

Status: Accepted

## Context
HeatCheck combines tabular machine learning (DuckDB, LightGBM, SHAP, MLflow) with a backend product platform (REST API, auth, rate limiting, PostgreSQL persistence, Redis caching, Kafka event consumption, and an LLM tool-calling agent). A Python-only FastAPI backend would be faster to prototype, but enterprise retail engineering teams (including Nike ITC Bengaluru backend/platform roles) standardize on Java + Spring Boot for high-throughput, strongly typed, observable operational services.

## Decision
Split responsibilities cleanly by domain:
- **Python (`pipelines/` and `ml-service/`):** Owns data ingestion, feature engineering, backtesting, model registry, and a stateless FastAPI inference service (`/score`, `/explain`, `/whatif`).
- **Java 21 / Spring Boot (`core-api/`):** Owns the public versioned REST API, system-of-record persistence (PostgreSQL), caching and rate limiting (Redis), Kafka flag consumption, resilience (Resilience4j), observability, and the LLM agent orchestration loop.

## Alternatives Considered
- **Python-only (FastAPI monolith):** Simpler deployment and single runtime, but misses the opportunity to demonstrate JVM platform engineering, Spring Boot hexagonal architecture, JUnit/Testcontainers/ArchUnit, and polyglot service resilience (timeouts, retries, circuit breakers, OpenAPI contract testing).
- **Java-only (ONNX / DJL inference inside Spring Boot):** Avoids a network hop for inference, but adds friction for SHAP TreeExplainer explanations and iterative feature/counterfactual experimentation.

## Consequences
- **Positive:** Clear separation between offline/online ML and transactional platform concerns; realistic cross-service boundary for resilience, tracing, and contract testing.
- **Negative:** Two runtimes to build, lint, test, and containerize; requires explicit OpenAPI contract checks between `core-api` and `ml-service`.
- **Follow-ups:** Enforce an OpenAPI breaking-change check in CI (Phase 3–4) and wrap `ml-service` calls in Resilience4j timeouts, retries, and circuit breakers (Phase 4).
