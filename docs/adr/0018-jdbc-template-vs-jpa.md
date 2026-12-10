# ADR-0018: Spring `JdbcTemplate` / Data JDBC Over JPA / Hibernate in `core-api`

Status: Accepted

## Context
`core-api` persists operational tables in PostgreSQL 16: `families`, `model_versions`, range-partitioned `weekly_scores`, `reasons`, `flags`, `simulations`, and `audit_log`. Key access patterns include:
- High-throughput bulk upserts (`INSERT ... ON CONFLICT DO UPDATE`) of ~4,000 rows per weekly scoring run.
- Composite-key partitioned table queries (`weekly_scores` partitioned by `week_start`) with deterministic `EXPLAIN ANALYZE` plans.
- Strict hexagonal separation (`domain` has zero framework or `jakarta.persistence` annotations).

## Decision
Use **Spring `JdbcTemplate` / `NamedParameterJdbcTemplate`** (with explicit SQL and Flyway migrations) in `core-api/adapters` instead of JPA / Hibernate.

## Alternatives Considered
- **Spring Data JPA / Hibernate:** Fast for simple CRUD, but introduces impedance mismatch with PostgreSQL native range partitioning, requires duplicate `@Entity` classes alongside pure `domain` records, hides SQL behind ORM proxies (risking N+1 queries), and makes `ON CONFLICT` upserts and `EXPLAIN ANALYZE` tuning awkward.
- **jOOQ:** Type-safe SQL DSL, but adds code-generation build complexity beyond our "prefer boring, widely used technology" rule (Operating Contract Rule 9).

## Consequences
- **Positive:** Full control over PostgreSQL `ON CONFLICT` batch upserts, partitioned table queries, and `EXPLAIN ANALYZE` plans; zero ORM magic or lazy-loading exceptions; trivial mapping directly to pure Java 21 `domain` records.
- **Negative:** Explicit SQL row mappers (~10–20 lines per repository) instead of derived method names.
