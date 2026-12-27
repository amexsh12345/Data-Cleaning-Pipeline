"""Deterministic coordinator with bounded workers, transactional resume and delivery."""

from __future__ import annotations

from collections import deque
from concurrent.futures import ProcessPoolExecutor
import json
import logging
import multiprocessing
from pathlib import Path
import time

from .cleaning import transform_batch
from .config import fingerprint, validate
from .deduplication import MinHashDeduplicator, SemanticDeduplicator, digest, exact_keys
from .readers import batches, discover, file_hash, read_records
from .reporting import MemoryMonitor, build_report
from .schema import text_of
from .state import State, exclusive_run
from .writers import export_snapshot

logger = logging.getLogger(__name__)


def ordered_transform(jobs, config, executor=None):
    """Submit at most workers * max_pending batches and consume in input order."""
    if executor is None:
        for job in jobs:
            for attempt in range(config["retries"] + 1):
                try:
                    result = transform_batch(job, config)
                    break
                except Exception:
                    if attempt == config["retries"]:
                        raise
            yield result
        return
    queue = deque()
    iterator = iter(jobs)
    limit = config["workers"] * config["max_pending"]
    exhausted = False
    while queue or not exhausted:
        while not exhausted and len(queue) < limit:
            try:
                job = next(iterator)
            except StopIteration:
                exhausted = True
                break
            queue.append((job, executor.submit(transform_batch, job, config)))
        if queue:
            job, future = queue.popleft()
            for attempt in range(config["retries"] + 1):
                try:
                    result = future.result()
                    break
                except Exception:
                    if attempt == config["retries"]:
                        raise
                    future = executor.submit(transform_batch, job, config)
            yield result


class Coordinator:
    def __init__(self, state: State, config: dict):
        self.state, self.config = state, config
        d, q = config["deduplication"], config["quality"]
        self.memory = (
            dict(state.db.execute("SELECT key,uid FROM exact_keys")) if d["backend"] == "memory" else None
        )
        self.near = (
            MinHashDeduplicator(
                d["threshold"], d["num_perm"], d["shingle_size"], d["min_chars"], config["random_seed"]
            )
            if d["approximate"]
            else None
        )
        self.semantic = (
            SemanticDeduplicator(
                d["embedding_model"],
                d["semantic_threshold"],
                device=q["device"],
                local_files_only=q["local_files_only"],
            )
            if d["semantic"]
            else None
        )
        if self.near or self.semantic:
            for row in state.db.execute("SELECT uid,payload FROM decisions WHERE status='kept' ORDER BY seq"):
                text = text_of(json.loads(row["payload"]))
                if self.near:
                    self.near.add(row["uid"], text)
                if self.semantic:
                    self.semantic.add(row["uid"], text)
        self.model_quality = None
        if q["ppl_model"] or q["clip_model"] or q["classifier_model"]:
            from .models import ModelQuality

            self.model_quality = ModelQuality(config)

    def commit(self, results: list[dict], seconds: float):
        state, c = self.state, self.config
        commit_started = time.perf_counter()
        if self.model_quality:
            self.model_quality.apply(results)
        # No continuation in this process after a failed commit: transient in-memory indexes are rebuilt on restart.
        with state.db:
            for result in results:
                uid = f"{result['source']}:{result['position']}"
                if result["status"] == "kept":
                    self._deduplicate(result, uid)
                state.insert(result, uid, c["reporting"]["include_rejected_payload"])
                state.db.execute(
                    "UPDATE sources SET position=? WHERE source=?", (result["position"], result["source"])
                )
            state.set(
                "processing_seconds",
                state.get("processing_seconds", 0.0) + seconds + time.perf_counter() - commit_started,
            )

    def _deduplicate(self, result, uid):
        d, state = self.config["deduplication"], self.state
        try:
            keys = exact_keys(result, d["mode"])
        except ValueError:
            result.update(status="validation_failed", reasons=["missing_dedup_id"])
            return
        conflicts = []
        for key in keys:
            if self.memory is not None:
                representative = self.memory.get(key)
            else:
                row = state.db.execute("SELECT uid FROM exact_keys WHERE key=?", (key,)).fetchone()
                representative = row[0] if row else None
            if representative and representative not in conflicts:
                conflicts.append(representative)
        if conflicts and d["keep"] == "first":
            result.update(status="exact_duplicate", reasons=["exact_duplicate"], representative=conflicts[0])
            return
        if conflicts:
            for old in conflicts:
                state.db.execute(
                    "UPDATE decisions SET status='exact_duplicate', reasons=?, representative=? WHERE uid=?",
                    (json.dumps(["superseded_by_last"]), uid, old),
                )
                if not self.config["reporting"]["include_rejected_payload"]:
                    state.db.execute("UPDATE decisions SET payload=NULL WHERE uid=?", (old,))
                state.db.execute("UPDATE decisions SET representative=? WHERE representative=?", (uid, old))
                state.db.execute("DELETE FROM exact_keys WHERE uid=?", (old,))
                if self.memory is not None:
                    self.memory = {key: value for key, value in self.memory.items() if value != old}
        for name, dedup in (("near_duplicate", self.near), ("semantic_duplicate", self.semantic)):
            match = dedup.find(result["text"]) if dedup else None
            if match:
                result.update(status=name, reasons=[name], representative=match[0], similarity=match[1])
                return
        for key in keys:
            state.db.execute("INSERT OR REPLACE INTO exact_keys VALUES (?,?)", (key, uid))
            if self.memory is not None:
                self.memory[key] = uid
        if self.near:
            self.near.add(uid, result["text"])
        if self.semantic:
            self.semantic.add(uid, result["text"])


def run_pipeline(config: dict, *, fail_after_batches: int | None = None, fail_before_publish=False) -> dict:
    """Resume the same contract, append immutable sources, publish one consistent snapshot.

    Failure hooks are for integration tests; they are not exposed in the production CLI.
    """
    validate(config)
    files = discover(config["input"])
    output = Path(config["output"]).resolve()
    for path in files:
        if output == path or output in path.parents:
            raise ValueError("input cannot be inside output")
    for raw in config["input"]:
        root = Path(raw).resolve()
        if root.is_dir() and (root == output or root in output.parents):
            raise ValueError("output cannot be inside an input directory")
    completed_batches = 0
    with exclusive_run(output), MemoryMonitor() as memory:
        state = State(output / "state.sqlite", fingerprint(config), config["resume"])
        coordinator = None
        try:
            sources = []
            for path in files:
                checksum = file_hash(path)
                source = f"{path.name}-{digest(str(path))[:12]}"
                previous = state.db.execute("SELECT * FROM sources WHERE path=?", (str(path),)).fetchone()
                if previous and previous["checksum"] != checksum:
                    raise ValueError(
                        f"source changed since checkpoint: {path.name}; use a new output directory"
                    )
                if not previous:
                    with state.db:
                        state.db.execute(
                            "INSERT INTO sources(source,path,checksum,bytes) VALUES (?,?,?,?)",
                            (source, str(path), checksum, path.stat().st_size),
                        )
                sources.append((path, source, checksum))
            coordinator = Coordinator(state, config)
            executor = (
                ProcessPoolExecutor(
                    max_workers=config["workers"], mp_context=multiprocessing.get_context("spawn")
                )
                if config["workers"] > 1
                else None
            )
            try:
                for path, source, checksum in sources:
                    info = state.db.execute(
                        "SELECT complete,position FROM sources WHERE source=?", (source,)
                    ).fetchone()
                    if info["complete"]:
                        continue
                    position = info["position"]
                    stream = (
                        r
                        for r in read_records(path, source, config["batch_size"], config["encoding"])
                        if r.position > position
                    )
                    started = time.perf_counter()
                    for results in ordered_transform(batches(stream, config["batch_size"]), config, executor):
                        coordinator.commit(results, time.perf_counter() - started)
                        completed_batches += 1
                        if fail_after_batches and completed_batches >= fail_after_batches:
                            raise RuntimeError("injected interruption after committed batch")
                        started = time.perf_counter()
                    if file_hash(path) != checksum:
                        raise ValueError(f"source mutated during processing: {path.name}")
                    with state.db:
                        state.db.execute("UPDATE sources SET complete=1 WHERE source=?", (source,))
            finally:
                if executor:
                    executor.shutdown(wait=True, cancel_futures=True)
            peak = max(memory.peak, state.get("peak_rss", 0))
            with state.db:
                state.set("peak_rss", peak)
            report = build_report(state, state.get("processing_seconds", 0), peak)
            manifest = export_snapshot(state, output, config, report, fail_before_publish, monitor=memory)
            report = json.loads((output / manifest["report"]).read_text(encoding="utf-8"))
            with state.db:
                state.set("peak_rss", max(memory.peak, report["peak_rss_bytes_parent_and_children"]))
            logger.info(
                "Published version %s: read=%d kept=%d",
                manifest["version"],
                report["read_records"],
                report["kept_records"],
            )
            return {"manifest": manifest, "report": report}
        finally:
            if coordinator and coordinator.model_quality and coordinator.model_quality.clip:
                coordinator.model_quality.clip.close()
            state.close()
