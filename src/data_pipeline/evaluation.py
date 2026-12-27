"""Labeled dedup metrics, cross-split overlap and reusable DuckDB analysis."""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

from .deduplication import MinHashDeduplicator, digest
from .schema import text_of


def classification_metrics(expected_duplicate, predicted_duplicate):
    if len(expected_duplicate) != len(predicted_duplicate):
        raise ValueError("label lengths differ")
    tp = sum(bool(e) and bool(p) for e, p in zip(expected_duplicate, predicted_duplicate))
    fp = sum(not e and bool(p) for e, p in zip(expected_duplicate, predicted_duplicate))
    fn = sum(bool(e) and not p for e, p in zip(expected_duplicate, predicted_duplicate))
    tn = sum(not e and not p for e, p in zip(expected_duplicate, predicted_duplicate))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": precision,
        "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        "false_deletion_rate": fp / (fp + tn) if fp + tn else 0.0,
        "missed_duplicate_rate": fn / (fn + tp) if fn + tp else 0.0,
    }


def split_leakage(records, threshold=0.85, num_perm=128, seed=42):
    """Separate indexes per split prevent same-split representatives hiding leakage."""
    indexes, exact, overlaps = {}, defaultdict(list), []
    for index, record in enumerate(records):
        split = record.get("split", "unspecified")
        text = text_of(record)
        uid = str(record.get("id", index)) + f":{index}"
        key = digest(" ".join(text.casefold().split()))
        seen = set()
        for prior_split, prior_uid in exact[key]:
            if prior_split != split:
                overlaps.append(
                    {
                        "record": uid,
                        "split": split,
                        "representative": prior_uid,
                        "representative_split": prior_split,
                        "kind": "exact",
                        "similarity": 1.0,
                    }
                )
                seen.add(prior_split)
        for prior_split, dedup in indexes.items():
            if prior_split != split and prior_split not in seen:
                match = dedup.find(text)
                if match:
                    overlaps.append(
                        {
                            "record": uid,
                            "split": split,
                            "representative": match[0],
                            "representative_split": prior_split,
                            "kind": "near",
                            "similarity": match[1],
                        }
                    )
        if split not in indexes:
            indexes[split] = MinHashDeduplicator(threshold, num_perm, seed=seed)
        indexes[split].add(uid, text)
        exact[key].append((split, uid))
    return {
        "overlaps": overlaps,
        "count": len(overlaps),
        "limitation": "LSH recall is probabilistic; overlaps are representative links, not exhaustive pairs",
    }


DEFAULT_SQL = """
SELECT batch, source, COUNT(*) AS input_records,
       COUNT(*) FILTER (WHERE status='kept') AS kept,
       AVG(CASE WHEN status='kept' THEN 1.0 ELSE 0.0 END) AS retention,
       AVG(CASE WHEN status LIKE '%duplicate' THEN 1.0 ELSE 0.0 END) AS duplicate_ratio
FROM audit GROUP BY batch, source ORDER BY batch, source
"""


def analyze_outputs(outputs: list[Path], sql=None):
    import duckdb

    connection = duckdb.connect()
    try:
        connection.execute(
            "CREATE TABLE audit(batch VARCHAR, batch_time VARCHAR, uid VARCHAR, source VARCHAR, status VARCHAR, metrics JSON)"
        )
        for output in outputs:
            output = Path(output)
            manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
            directory = output / Path(manifest["report"]).parent
            if (directory / "audit.jsonl").stat().st_size == 0:
                continue
            # DuckDB reads the audit JSONL directly; parameterization keeps paths out of SQL text.
            connection.execute(
                """INSERT INTO audit SELECT ?, ?, uid, source, status, to_json(metrics)
                                  FROM read_json_auto(?)""",
                [manifest["version"], manifest.get("created_at", ""), str(directory / "audit.jsonl")],
            )
            parquet_paths = [str(output / path) for path in manifest["shards"] if path.endswith(".parquet")]
            if parquet_paths:
                relation = connection.read_parquet(parquet_paths)
                relation.create_view(
                    "clean_parquet_" + str(len(connection.execute("SHOW TABLES").fetchall()))
                )
        result = connection.execute(sql or DEFAULT_SQL)
        columns = [d[0] for d in result.description]
        return [dict(zip(columns, row)) for row in result.fetchall()]
    finally:
        connection.close()
