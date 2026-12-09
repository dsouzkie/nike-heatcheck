# ADR-0002: Monorepo Layout and Hexagonal Boundaries in Core API

Status: Accepted

## Context
HeatCheck spans four deployable components (`pipelines`, `ml-service`, `core-api`, `web`) plus IaC, load tests, agent evaluations, and documentation. Inside `core-api`, mixing Spring Data entities, REST controllers, Kafka listeners, and business rules creates tight coupling and slows down unit tests.

## Decision
1. Use a **single monorepo** with top-level directories per component (`pipelines/`, `ml-service/`, `core-api/`, `web/`, `agent-evals/`, `perf/`, `deploy/`, `docs/`).
2. Structure `core-api/` as a **Gradle multi-module project** enforcing hexagonal (ports-and-adapters) architecture:
   - `domain`: Pure Java 21 models, value objects, and domain rules with zero Spring or persistence dependencies.
   - `application`: Use cases, port interfaces (`RateLimiter`, `LlmClient`, repositories), and orchestration logic.
   - `adapters`: Spring Boot wiring, REST controllers, JPA/JDBC repositories, Kafka consumer, Redis adapter, `ml-service` HTTP client, and LLM provider adapters.

## Alternatives Considered
- **Polyrepo (one repo per service):** Realistic for large organizations, but adds unnecessary overhead for a solo portfolio project and makes atomic cross-service contract changes harder.
- **Layered single-module Spring Boot app:** Faster initial setup, but makes it easy for framework annotations to leak into domain logic.

## Consequences
- **Positive:** Single clone and `make up` brings up the entire system; `domain` unit tests run in milliseconds without Spring context startup; ArchUnit tests can mechanically enforce dependency direction.
- **Negative:** Slightly more Gradle boilerplate upfront; CI must selectively or efficiently run checks across Java, Python, and TypeScript.
- **Follow-ups:** Add ArchUnit rules in Phase 4 asserting that `domain` has no imports from `org.springframework.*`, `jakarta.persistence.*`, or `adapters`.
