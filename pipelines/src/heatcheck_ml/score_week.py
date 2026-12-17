"""Weekly batch scoring job: persists scores + feature snapshot and emits FlagRaised events."""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import duckdb
import numpy as np
import pandas as pd

from heatcheck_ml.export_model import DEFAULT_MODEL_VERSION, NativeModelBundle
from heatcheck_ml.features import FEATURE_COLUMNS

HEATCHECK_EVENT_NAMESPACE = uuid.UUID("7f3b6c30-8f4b-4b2a-9a3f-1234567890ab")
FLAG_RAISED_SCHEMA_VERSION = "1.0"
DEFAULT_TOPIC = "heatcheck.flags.v1"


def deterministic_event_id(family_id: str, week_start: str, model_version: str) -> str:
    """Return deterministic UUIDv5 for idempotent FlagRaised publishing/deduplication."""
    return str(uuid.uuid5(HEATCHECK_EVENT_NAMESPACE, f"{family_id}:{week_start}:{model_version}"))


class EventPublisher(Protocol):
    """Port for publishing FlagRaised events keyed by family_id."""

    def publish(self, key: str, payload: dict[str, Any]) -> None: ...


class InMemoryEventPublisher:
    """In-memory publisher for unit and integration tests."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, key: str, payload: dict[str, Any]) -> None:
        self.events.append((key, payload))


class JsonlEventPublisher:
    """Local JSONL publisher for dry-runs when Kafka/Redpanda is offline."""

    def __init__(self, out_path: Path) -> None:
        self.out_path = out_path
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        self.out_path.write_text("", encoding="utf-8")

    def publish(self, key: str, payload: dict[str, Any]) -> None:
        record = {"key": key, "payload": payload}
        with self.out_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")


class KafkaEventPublisher:
    """Kafka/Redpanda publisher (lazy-imports kafka-python when broker publishing is enabled)."""

    def __init__(self, bootstrap_servers: str, topic: str = DEFAULT_TOPIC) -> None:
        from kafka import KafkaProducer  # type: ignore[import-not-found]

        self.topic = topic
        self._producer = KafkaProducer(
            bootstrap_servers=bootstrap_servers,
            key_serializer=lambda k: str(k).encode("utf-8"),
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        )

    def publish(self, key: str, payload: dict[str, Any]) -> None:
        self._producer.send(self.topic, key=key, value=payload)

    def flush_and_close(self) -> None:
        self._producer.flush()
        self._producer.close()


def run_weekly_scoring(
    week: str,
    features_path: Path,
    labels_path: Path,
    model_dir: Path,
    scores_dir: Path,
    publisher: EventPublisher,
    top_k: int = 50,
    top_reasons_k: int = 3,
) -> dict[str, Any]:
    """Score eligible families for ``week``, persist scores + snapshot, emit FlagRaised events."""
    bundle = NativeModelBundle.load(model_dir)
    feat_cols = ", ".join(f"f.{c}" for c in FEATURE_COLUMNS)

    con = duckdb.connect()
    try:
        cohort = con.execute(
            f"""
            SELECT
                f.family_id,
                f.week_start,
                {feat_cols}
            FROM read_parquet('{features_path.as_posix()}') AS f
            INNER JOIN read_parquet('{labels_path.as_posix()}') AS l
                ON f.family_id = l.family_id AND f.week_start = l.week_start
            WHERE f.week_start = DATE '{week}'
              AND l.is_eligible = TRUE
            ORDER BY f.family_id
            """
        ).df()
    finally:
        con.close()

    if len(cohort) == 0:
        raise ValueError(f"No eligible families found for week '{week}'.")

    x = cohort[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
    raw_scores, cal_probs = bundle.score_matrix(x)

    # Deterministic authoritative weekly ranking: raw_score desc, family_id asc
    order = sorted(
        range(len(cohort)),
        key=lambda i: (-float(raw_scores[i]), str(cohort.iloc[i]["family_id"])),
    )
    ranks = np.empty(len(cohort), dtype=int)
    for rank_pos, orig_idx in enumerate(order, start=1):
        ranks[orig_idx] = rank_pos

    is_flagged = ranks <= top_k

    scores_df = pd.DataFrame(
        {
            "family_id": cohort["family_id"].astype(str),
            "week_start": pd.to_datetime(cohort["week_start"]).dt.date,
            "raw_score": raw_scores,
            "calibrated_prob": cal_probs,
            "rank": ranks,
            "is_flagged": is_flagged,
            "model_version": bundle.model_version,
        }
    )

    week_dir = scores_dir / f"week={week}"
    week_dir.mkdir(parents=True, exist_ok=True)
    scores_out = week_dir / "scores.parquet"
    ndjson_out = week_dir / "scores.ndjson"
    snap_out = week_dir / "feature_snapshot.parquet"

    con = duckdb.connect()
    try:
        con.register("scores_df", scores_df)
        con.register("cohort_df", cohort)
        con.execute(f"COPY scores_df TO '{scores_out.as_posix()}' (FORMAT PARQUET)")
        con.execute(f"COPY cohort_df TO '{snap_out.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()

    # ADR-0017: write scores.ndjson so core-api ingests full weekly scores without Parquet in Java
    with ndjson_out.open("w", encoding="utf-8") as nf:
        for idx in order:
            rec = {
                "family_id": str(cohort.iloc[idx]["family_id"]),
                "week_start": week,
                "raw_score": float(raw_scores[idx]),
                "calibrated_prob": float(cal_probs[idx]),
                "rank": int(ranks[idx]),
                "is_flagged": bool(is_flagged[idx]),
                "model_version": bundle.model_version,
            }
            nf.write(json.dumps(rec) + "\n")

    # Compute SHAP reasons and publish FlagRaised events ONLY for flagged families (rank <= top_k)
    flagged_indices = [idx for idx in order if ranks[idx] <= top_k]
    flagged_x = x[flagged_indices]
    reasons_batch = bundle.explain_matrix(flagged_x, top_k=top_reasons_k)
    produced_at = datetime.now(UTC).isoformat()

    for pos, idx in enumerate(flagged_indices):
        fam_id = str(cohort.iloc[idx]["family_id"])
        event = {
            "schema_version": FLAG_RAISED_SCHEMA_VERSION,
            "event_id": deterministic_event_id(fam_id, week, bundle.model_version),
            "family_id": fam_id,
            "week_start": week,
            "raw_score": float(raw_scores[idx]),
            "calibrated_prob": float(cal_probs[idx]),
            "rank": int(ranks[idx]),
            "model_version": bundle.model_version,
            "top_reasons": [
                {
                    "feature": r.feature,
                    "value": r.value,
                    "contribution": r.contribution,
                    "unit": r.unit,
                    "direction": r.direction,
                    "text": r.text,
                }
                for r in reasons_batch[pos]
            ],
            "produced_at": produced_at,
        }
        publisher.publish(key=fam_id, payload=event)

    return {
        "week": week,
        "model_version": bundle.model_version,
        "n_scored": int(len(cohort)),
        "n_flagged": int(len(flagged_indices)),
        "scores_path": str(scores_out),
        "scores_ndjson_path": str(ndjson_out),
        "snapshot_path": str(snap_out),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run HeatCheck weekly batch scoring job.")
    parser.add_argument("--week", type=str, required=True, help="ISO week Monday YYYY-MM-DD")
    parser.add_argument(
        "--features-path", type=Path, default=Path("data/features/family_week_features.parquet")
    )
    parser.add_argument(
        "--labels-path", type=Path, default=Path("data/features/family_week_labels.parquet")
    )
    parser.add_argument(
        "--model-dir", type=Path, default=Path("data/models") / DEFAULT_MODEL_VERSION
    )
    parser.add_argument("--scores-dir", type=Path, default=Path("data/scores"))
    parser.add_argument("--top-k", type=int, default=50)
    parser.add_argument("--kafka-bootstrap", type=str, default=None)
    parser.add_argument("--topic", type=str, default=DEFAULT_TOPIC)
    args = parser.parse_args(argv)

    publisher: EventPublisher
    kafka_pub: KafkaEventPublisher | None = None
    if args.kafka_bootstrap:
        kafka_pub = KafkaEventPublisher(args.kafka_bootstrap, topic=args.topic)
        publisher = kafka_pub
    else:
        publisher = JsonlEventPublisher(args.scores_dir / f"week={args.week}" / "flags.jsonl")

    summary = run_weekly_scoring(
        week=args.week,
        features_path=args.features_path,
        labels_path=args.labels_path,
        model_dir=args.model_dir,
        scores_dir=args.scores_dir,
        publisher=publisher,
        top_k=args.top_k,
    )
    if kafka_pub is not None:
        kafka_pub.flush_and_close()
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
