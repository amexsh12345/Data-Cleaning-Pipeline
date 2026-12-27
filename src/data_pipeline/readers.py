"""Bounded readers with stable record positions and isolated JSONL errors."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Iterator


class _UTF8Stream:
    """Incrementally transcode the configured encoding without a full-file copy."""

    def __init__(self, text_handle):
        self.handle, self.pending = text_handle, b""

    def read(self, size=-1):
        if size == 0:
            return b""
        if size < 0:
            raise ValueError("unbounded reads are disabled")
        while len(self.pending) < size:
            text = self.handle.read(max(1, (size - len(self.pending)) // 4))
            if not text:
                break
            self.pending += text.encode("utf-8")
        result, self.pending = self.pending[:size], self.pending[size:]
        return result


@dataclass
class Record:
    source: str
    position: int
    payload: Any = None
    error: str | None = None
    raw_hash: str = ""


def file_hash(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def discover(inputs: list[str]) -> list[Path]:
    files: set[Path] = set()
    for name in inputs:
        path = Path(name).resolve()
        if not path.exists():
            raise FileNotFoundError(name)
        if path.is_file():
            if path.suffix.lower() not in {".json", ".jsonl", ".parquet"}:
                raise ValueError(f"unsupported input format: {path.suffix}")
            files.add(path)
        else:
            files.update(
                p.resolve()
                for p in path.rglob("*")
                if p.is_file() and p.suffix.lower() in {".json", ".jsonl", ".parquet"}
            )
    if not files:
        raise ValueError("no supported input files")
    return sorted(files, key=lambda p: p.as_posix())


def read_records(
    path: Path, source: str, batch_size: int = 128, encoding: str = "utf-8-sig"
) -> Iterator[Record]:
    if path.suffix.lower() == ".jsonl":
        with path.open("rb") as handle:
            for line_number, raw in enumerate(handle, 1):
                if not raw.strip():
                    continue  # Blank physical lines are excluded from input record counts.
                digest = hashlib.sha256(raw).hexdigest()
                try:
                    value = json.loads(raw.decode(encoding))
                    yield Record(source, line_number, value, raw_hash=digest)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    yield Record(source, line_number, error="invalid_encoding_or_json", raw_hash=digest)
    elif path.suffix.lower() == ".json":
        import ijson

        # Validate the container before incrementally decoding its elements.
        with path.open("r", encoding=encoding) as handle:
            first = next((ch for ch in iter(lambda: handle.read(1), "") if not ch.isspace()), "")
        if not first:
            return
        if first != "[":
            yield Record(source, 1, error="json_root_must_be_array")
            return
        try:
            with path.open("r", encoding=encoding) as handle:
                for index, value in enumerate(ijson.items(_UTF8Stream(handle), "item", use_float=True), 1):
                    yield Record(source, index, value)
        except (ijson.JSONError, UnicodeDecodeError) as error:
            # Container corruption is fatal: partial JSON arrays are never silently delivered.
            raise ValueError(f"corrupt JSON array in {path.name}") from error
    else:
        import pyarrow.parquet as pq

        index = 0
        for batch in pq.ParquetFile(path).iter_batches(batch_size=batch_size):
            for value in batch.to_pylist():
                index += 1
                if "record_json" in value and "_pipeline_json" in value:
                    value = json.loads(value["record_json"])
                yield Record(source, index, value)


def batches(records: Iterable, size: int) -> Iterator[list]:
    batch = []
    for record in records:
        batch.append(record)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch
