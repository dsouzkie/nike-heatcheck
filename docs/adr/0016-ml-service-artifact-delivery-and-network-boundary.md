# ADR-0016: `ml-service` Artifact Delivery (Volume vs. Object Store) and Internal-Only Network Boundary

Status: Accepted

## Context
`ml-service` requires read-only access to two sets of files at runtime:
1. The native LightGBM model bundle (`model.txt` + `metadata.json`, ~2 MB).
2. Weekly persisted feature snapshots (`week=YYYY-MM-DD/feature_snapshot.parquet`, ~2 MB/week) for `/explain` and `/whatif`.

Additionally, we must decide whether `ml-service` terminates end-user JWT authentication itself or operates strictly as an internal service behind `core-api`.

## Decision
1. **Artifact & Snapshot Delivery:**
   - **Local development (`docker-compose.yml`):** Mount `./data/models:/app/data/models:ro` and `./data/scores:/app/data/scores:ro` as read-only bind volumes into the `ml-service` container.
   - **Cloud / Kubernetes deployment (`deploy/helm`, `deploy/terraform` in Phase 7):** Store versioned model bundles and weekly `feature_snapshot.parquet` files in an object store (AWS S3 bucket, e.g., `s3://heatcheck-artifacts/models/<version>/` and `s3://heatcheck-artifacts/scores/week=YYYY-MM-DD/`). An init container (or startup sync hook) fetches the pinned `MODEL_VERSION` into an ephemeral `emptyDir` volume before `uvicorn` starts, and `FeatureSnapshotStore` reads snapshots from the synced directory or via DuckDB `httpfs`/S3 read-only IAM role. Model artifacts are **never** baked into the container image so models can be rolled back without rebuilding Docker images.
2. **Internal-Only / Unauthenticated Network Boundary:**
   - `ml-service` is **internal-only and unauthenticated**. It has no public ingress, no user session state, and no PII.
   - All external authentication (JWT), role-based authorization (`PLANNER`, `ADMIN`), rate limiting, and audit logging are enforced at the **`core-api` (Java / Spring Boot)** boundary. In Docker Compose and Kubernetes/AWS, `ml-service` listens only on the private internal service network (`ClusterIP` / private ECS subnet security group allowing ingress strictly from `core-api`).

## Alternatives Considered
- **Baking `model.txt` into the Docker image:** Simplifies startup, but couples model rollouts to CI image builds and cannot serve newly generated weekly `feature_snapshot.parquet` files.
- **Adding JWT validation directly in `ml-service`:** Duplicates auth configuration across Java and Python for a service that is never exposed outside the private network; mTLS or VPC security groups handle service-to-service trust in production.

## Consequences
- **Positive:** Fast container startup without bloating images; clean separation between edge security (`core-api`) and stateless compute (`ml-service`); identical `MODEL_DIR`/`SCORES_DIR` interface in local Docker and Kubernetes/AWS.
- **Negative:** Requires documenting clearly in `docs/runbook.md` and Terraform security groups that port `8001` must never be exposed publicly.
