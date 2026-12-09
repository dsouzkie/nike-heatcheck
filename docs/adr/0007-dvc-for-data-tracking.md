# ADR-0007: DVC for Data and Pipeline Stage Tracking

Status: Accepted

## Context
The H&M Personalized Fashion Recommendations dataset (`transactions_train.csv` alone is ~3.5 GB uncompressed, ~31M rows) cannot be committed to Git, and derived Parquet datasets (`curated`, `features`) must be reproducible from raw inputs without bloating repository history.

## Decision
Use **DVC (Data Version Control)** with `pipelines/dvc.yaml` to declare pipeline stages (`ingest -> curate -> labels -> features -> train -> evaluate`) and track data/artifact checksums in `dvc.lock` while keeping raw and derived data directories gitignored.

## Alternatives Considered
- **Git LFS:** Stores large files in Git remote storage, incurring LFS bandwidth/storage limits and lacking built-in DAG stage tracking.
- **Manual shell scripts without lineage tracking:** Simpler initially, but provides no hash-based reproducibility or automatic stage invalidation when feature code changes.

## Consequences
- **Positive:** Clean Git history with zero raw data committed; reproducible DAG from raw CSVs to evaluated model; familiar MLOps practice.
- **Negative:** Contributors must install DVC (included in `pipelines/` dev environment) or invoke the underlying Python modules directly via `make data` / `make train`.
- **Follow-ups:** Wire `ingest` stage in Phase 0, `labels` and `features` stages in Phase 1, and `train`/`evaluate` stages in Phase 2.
