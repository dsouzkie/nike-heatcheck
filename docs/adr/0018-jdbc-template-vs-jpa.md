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

## Operational Note: PostgreSQL Default-Partition Trap (`weekly_scores_default`)
`V1__initial_schema.sql` creates `weekly_scores_default` so unlisted future weeks never fail ingestion. However, PostgreSQL **forbids attaching or creating an explicit range partition** (e.g., `weekly_scores_2025`) if `weekly_scores_default` already contains rows within that range. Procedure to split out a new partition safely:
1. Begin a transaction and copy rows for the target range from `weekly_scores_default` into a staging table (`CREATE TEMP TABLE _move AS SELECT * FROM weekly_scores_default WHERE week_start >= ... AND week_start < ...`).
2. Delete those rows from `weekly_scores_default`.
3. Create the explicit partition (`CREATE TABLE weekly_scores_2025 PARTITION OF weekly_scores FOR VALUES FROM ('2025-01-01') TO ('2026-01-01')`).
4. Re-insert from `_move` into `weekly_scores` and commit.
