# ADR-0004: PostgreSQL Now, DynamoDB Access Pattern Modeled for Scale

Status: Accepted

## Context
`core-api` stores product families, weekly risk scores, SHAP reasons, flag workflow state (`NEW`, `ACKNOWLEDGED`, `DISMISSED`, `RESOLVED`), simulations, model versions, and audit logs. The primary read patterns are:
1. Paginated watchlist filtered by `minRisk`, `horizon`, and sorted by risk score.
2. Single-family detail with a weekly risk timeline.
3. Idempotent flag upserts by `(family_id, week_start, model_version)` and planner status updates.

## Decision
Use **PostgreSQL 16** (with Flyway migrations and weekly partitioning on `weekly_scores`) as the primary operational datastore. Keep persistence behind hexagonal repository ports so a DynamoDB-backed flag/score store can be swapped in without changing domain logic.

**When we would switch flags/scores to DynamoDB:**
- If write throughput scaled to tens of thousands of real-time SKU/store score updates per second across global regions, or if multi-region active-active low-latency key lookups (`PK = FAMILY#<id>`, `SK = WEEK#<iso_week>`) outweighed ad-hoc filtering/sorting.
- Under DynamoDB, the watchlist query (`minRisk` + sort by risk) would require a Global Secondary Index (`GSI1PK = WEEK#<iso_week>`, `GSI1SK = RISK#<padded_score>#<family_id>`), trading flexible multi-column filtering for predictable single-digit millisecond latency at massive scale.

## Alternatives Considered
- **DynamoDB (via LocalStack) from Day 1:** Good showcase for NoSQL, but adds friction for flexible watchlist filtering, relational audit trails, and transactional flag + audit_log writes.
- **MongoDB:** Flexible document schema, but less aligned with relational integrity and SQL query-plan (`EXPLAIN ANALYZE`) tuning.

## Consequences
- **Positive:** ACID transactions for flag state transitions + audit logging; straightforward indexing and `EXPLAIN ANALYZE` verification; mature Flyway + Testcontainers support.
- **Negative:** Requires deliberate partitioning and index maintenance as `weekly_scores` grows.
- **Follow-ups:** Capture `EXPLAIN ANALYZE` output for the watchlist query in `docs/design-doc.md` during Phase 4.
