"""Immutable shards and a manifest published only after all files are durable."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import uuid

from .readers import file_hash
from .reporting import write_reports
from .schema import text_of


def atomic_json(path: Path, value) -> None:
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


class ShardWriter:
    def __init__(self, directory: Path, size=10000, format="jsonl"):
        self.directory, self.size, self.format = directory, size, format
        self.count, self.paths, self.buffer = 0, [], []
        self.handle = None

    def write(self, record: dict):
        if self.format == "jsonl":
            if self.count % self.size == 0:
                self._close_handle()
                path = self.directory / f"clean-{len(self.paths):05d}.jsonl"
                self.paths.append(path)
                self.handle = path.open("w", encoding="utf-8", newline="\n")
            self.handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        else:
            self.buffer.append(record)
            if len(self.buffer) >= self.size:
                self._flush_parquet()
        self.count += 1

    def _close_handle(self):
        if self.handle:
            self.handle.flush()
            os.fsync(self.handle.fileno())
            self.handle.close()
            self.handle = None

    def _flush_parquet(self):
        if not self.buffer:
            return
        import pyarrow as pa
        import pyarrow.parquet as pq

        path = self.directory / f"clean-{len(self.paths):05d}.parquet"
        schema = pa.schema(
            [
                ("id", pa.string()),
                ("text", pa.string()),
                ("record_json", pa.string()),
                ("_pipeline_json", pa.string()),
            ]
        )
        rows = [
            {
                "id": str(r.get("id", "")),
                "text": text_of(r),
                "record_json": json.dumps(
                    {k: v for k, v in r.items() if k != "_pipeline"}, ensure_ascii=False
                ),
                "_pipeline_json": json.dumps(r["_pipeline"]),
            }
            for r in self.buffer
        ]
        pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)
        with path.open("r+b") as handle:
            os.fsync(handle.fileno())
        self.paths.append(path)
        self.buffer.clear()

    def close(self):
        self._close_handle()
        self._flush_parquet()


def export_snapshot(
    state, output: Path, config: dict, report: dict, fail_before_publish=False, monitor=None
) -> dict:
    sources = [
        {"source": r["source"], "sha256": r["checksum"], "bytes": r["bytes"]}
        for r in state.db.execute("SELECT * FROM sources ORDER BY source")
    ]
    sequence = state.db.execute("SELECT coalesce(max(seq),0) FROM decisions").fetchone()[0]
    revision = hashlib.sha256(
        json.dumps([state.get("contract"), sequence, sources], sort_keys=True).encode()
    ).hexdigest()
    current = output / "manifest.json"
    if current.exists():
        previous = json.loads(current.read_text(encoding="utf-8"))
        if previous.get("state_revision") == revision:
            for artifact in previous["files"]:
                path = (output / artifact["path"]).resolve()
                if output.resolve() not in path.parents or file_hash(path) != artifact["sha256"]:
                    raise ValueError("published artifact checksum mismatch")
            return previous
    generation = uuid.uuid4().hex
    directory = output / "deliveries" / generation
    directory.mkdir(parents=True)
    writer = ShardWriter(directory, config["shard_size"], config["output_format"])
    rng = random.Random(config["random_seed"])
    samples, sample_counts = defaultdict(list), defaultdict(int)
    capacity = config["reporting"]["review_per_stratum"]
    try:
        with (
            (directory / "rejected.jsonl").open("w", encoding="utf-8") as rejected,
            (directory / "duplicates.jsonl").open("w", encoding="utf-8") as duplicates,
            (directory / "audit.jsonl").open("w", encoding="utf-8") as audit,
        ):
            for row in state.db.execute("SELECT * FROM decisions ORDER BY seq"):
                metadata = {
                    key: row[key]
                    for key in (
                        "uid",
                        "source",
                        "position",
                        "status",
                        "raw_hash",
                        "content_hash",
                        "representative",
                        "similarity",
                    )
                }
                metadata.update(
                    reasons=json.loads(row["reasons"]),
                    flags=json.loads(row["flags"]),
                    metrics=json.loads(row["metrics"]),
                )
                audit.write(json.dumps(metadata, ensure_ascii=False) + "\n")
                if row["status"] == "kept":
                    record = json.loads(row["payload"])
                    record["_pipeline"] = metadata
                    writer.write(record)
                else:
                    record = {"_pipeline": metadata}
                    if row["payload"]:
                        record["record"] = json.loads(row["payload"])
                    target = duplicates if row["status"].endswith("duplicate") else rejected
                    target.write(json.dumps(record, ensure_ascii=False) + "\n")
                stratum = (metadata["status"], metadata["metrics"].get("language", "und"))
                sample_counts[stratum] += 1
                if len(samples[stratum]) < capacity:
                    samples[stratum].append(record)
                elif capacity:
                    index = rng.randrange(sample_counts[stratum])
                    if index < capacity:
                        samples[stratum][index] = record
        writer.close()
    finally:
        writer.close()
    assert writer.count == report["kept_records"]
    with (directory / "review.jsonl").open("w", encoding="utf-8") as handle:
        for stratum in sorted(samples):
            for sample in samples[stratum]:
                handle.write(json.dumps({"stratum": stratum, "sample": sample}, ensure_ascii=False) + "\n")
    if monitor is not None:
        report["peak_rss_bytes_parent_and_children"] = max(
            report["peak_rss_bytes_parent_and_children"], monitor.peak
        )
    write_reports(report, directory)
    files = []
    for path in sorted(directory.iterdir()):
        if path.is_file():
            # Sync every artifact, not just cleaned-data shards, before publishing the pointer.
            with path.open("r+b") as handle:
                os.fsync(handle.fileno())
            files.append(
                {
                    "path": path.relative_to(output).as_posix(),
                    "sha256": file_hash(path),
                    "bytes": path.stat().st_size,
                }
            )
    manifest = {
        "version": generation,
        "contract": state.get("contract"),
        "records": writer.count,
        "state_revision": revision,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "shards": [p.relative_to(output).as_posix() for p in writer.paths],
        "files": files,
        "report": (directory / "report.json").relative_to(output).as_posix(),
        "sources": sources,
    }
    if fail_before_publish:
        raise RuntimeError("injected failure before manifest publication")
    atomic_json(output / "manifest.json", manifest)
    return manifest


def delivered_records(output: str | Path):
    output = Path(output)
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    for name in manifest["shards"]:
        path = output / name
        if path.suffix == ".jsonl":
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    yield json.loads(line)
        else:
            import pyarrow.parquet as pq

            for batch in pq.ParquetFile(path).iter_batches(batch_size=128):
                for row in batch.to_pylist():
                    record = json.loads(row["record_json"])
                    record["_pipeline"] = json.loads(row["_pipeline_json"])
                    yield record
