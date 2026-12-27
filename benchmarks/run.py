"""Reproducible experiments. Each case uses an isolated subprocess, including RSS sampling.

Run from repository root: python benchmarks/run.py --sizes 10000 100000 --processes 1 2 4 8
The million-row generator is available with --sizes 1000000 --generate-only.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import itertools
import json
import os
from pathlib import Path
import platform
import random
import string
import subprocess
import sys
import time
import uuid

import psutil

from data_pipeline.cleaning import transform
from data_pipeline.config import load_config
from data_pipeline.deduplication import MinHashDeduplicator, SemanticDeduplicator, exact_keys
from data_pipeline.evaluation import classification_metrics
from data_pipeline.pipeline import run_pipeline
from data_pipeline.quality import features
from data_pipeline.readers import Record, batches, file_hash, read_records


def code_hash():
    root = Path(__file__).resolve().parents[1]
    hasher = hashlib.sha256()
    for path in sorted((root / "src").rglob("*.py")) + [Path(__file__).resolve()]:
        hasher.update(path.relative_to(root).as_posix().encode())
        hasher.update(path.read_bytes())
    return hasher.hexdigest()


def synthetic_records(count, seed=42):
    """Known literal/normalized/near duplicate groups; synthetic symbols are negative quality labels."""
    rng, base = random.Random(seed), ""
    for i in range(count):
        kind = i % 10
        if kind == 0 or kind >= 5:
            words = ["".join(rng.choices(string.ascii_lowercase, k=8)) for _ in range(20)]
            base = "Synthetic document " + " ".join(words)
            text, duplicate = base, False
        elif kind == 1:
            text, duplicate = base, True
        elif kind == 2:
            text, duplicate = "  " + base.upper().replace(" ", "   ") + "  ", True
        elif kind == 3:
            text, duplicate = base + " additional annotation", True
        else:
            text, duplicate = "!@#$%^&*" * 20 + str(i), False
        yield {
            "id": f"synthetic-{i}",
            "text": text,
            "domain": "synthetic",
            "duplicate_label": duplicate,
            "quality_label": kind != 4,
        }


def generate(directory, count, seed):
    directory.mkdir(parents=True, exist_ok=True)
    jsonl, array = directory / f"synthetic-{count}.jsonl", directory / f"synthetic-{count}.json"
    with jsonl.open("w", encoding="utf-8") as lines, array.open("w", encoding="utf-8") as whole:
        whole.write("[")
        for i, record in enumerate(synthetic_records(count, seed)):
            encoded = json.dumps(record, ensure_ascii=False)
            lines.write(encoded + "\n")
            whole.write(("," if i else "") + encoded)
        whole.write("]")
    return {
        "records": count,
        "jsonl_bytes": jsonl.stat().st_size,
        "jsonl_sha256": file_hash(jsonl),
        "array_bytes": array.stat().st_size,
        "seed": seed,
    }


def execute_case(case):
    path = Path(case["path"])
    started = time.perf_counter()
    result = dict(case)
    result["source_tree_sha256"] = code_hash()
    if case["experiment"] == "reading":
        mode = case["mode"]
        if mode == "full_array":
            with path.with_suffix(".json").open(encoding="utf-8") as handle:
                records = json.load(handle)
        elif mode == "full_jsonl":
            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        elif mode == "stream_jsonl":
            records = (r.payload for r in read_records(path, "benchmark"))
        else:
            records = itertools.chain.from_iterable(
                batches((r.payload for r in read_records(path, "benchmark")), 256)
            )
        count, checksum = 0, 0
        for record in records:
            count += 1
            checksum += len(record["text"])
        result.update(records=count, text_length_checksum=checksum)
    elif case["experiment"] in {"parallel", "scaling"}:
        c = load_config(
            overrides={
                "input": [str(path.resolve())],
                "output": case["output"],
                "workers": case["workers"],
                "batch_size": 256,
                "reporting": {"review_per_stratum": 0},
            }
        )
        report = run_pipeline(c)["report"]
        result.update(
            records=report["read_records"],
            kept=report["kept_records"],
            reported_processing_seconds=report["processing_seconds_cumulative"],
        )
    elif case["experiment"] == "dedup":
        c = load_config()
        records = [r.payload for r in itertools.islice(read_records(path, "benchmark"), case["limit"])]
        seen, predicted, expected = set(), [], []
        mode = case["mode"]
        near = MinHashDeduplicator(threshold=0.85, seed=42) if mode == "minhash" else None
        semantic = None
        if mode == "semantic":
            from sentence_transformers import SentenceTransformer

            encoder = SentenceTransformer(case["embedding"], local_files_only=True, device="cpu")
            # Batch inference then exact search, so this experiment measures the practical batch API.
            texts = [r["text"] for r in records]
            vectors = encoder.encode(texts, batch_size=32, normalize_embeddings=True)
            lookup = dict(zip(texts, vectors))

            class Encoder:
                def encode(self, texts, **kwargs):
                    return [lookup[t] for t in texts]

            semantic = SemanticDeduplicator(encoder=Encoder(), threshold=0.95)
        for i, record in enumerate(records):
            result_record = transform(Record("benchmark", i, record), c)
            # All methods include exact normalization except the explicitly raw baseline.
            keys = exact_keys(result_record, "raw" if mode == "raw" else "normalized")
            duplicate = any(key in seen for key in keys)
            text = record["text"]
            if not duplicate and near:
                duplicate = near.find(text) is not None
            if not duplicate and semantic:
                duplicate = semantic.find(text) is not None
            if not duplicate:
                seen.update(keys)
                if near:
                    near.add(str(i), text)
                if semantic:
                    semantic.add(str(i), text)
            predicted.append(duplicate)
            expected.append(record["duplicate_label"])
        result.update(records=len(records), metrics=classification_metrics(expected, predicted))
    else:
        expected, predicted = [], []
        for envelope in read_records(path, "benchmark"):
            record = envelope.payload
            expected.append(not record["quality_label"])
            predicted.append(features(record["text"])["score"] < case["threshold"])
        result.update(
            records=len(expected),
            kept=len(predicted) - sum(predicted),
            metrics=classification_metrics(expected, predicted),
        )
    result["case_seconds"] = time.perf_counter() - started
    result["throughput_records_per_second"] = result["records"] / max(result["case_seconds"], 1e-9)
    # Do not commit absolute local paths into public experiment evidence.
    result.pop("output", None)
    result["path"] = path.name
    if "embedding" in result:
        result["embedding"] = Path(result["embedding"]).name
    return result


def isolated_case(case, workspace):
    token = uuid.uuid4().hex
    parameters, result_file = workspace / (token + ".params.json"), workspace / (token + ".result.json")
    parameters.write_text(json.dumps(case), encoding="utf-8")
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--case",
        str(parameters),
        "--result",
        str(result_file),
    ]
    started, peak = time.perf_counter(), 0
    with (workspace / (token + ".stderr.log")).open("w", encoding="utf-8") as errors:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=errors)
        monitored = psutil.Process(process.pid)
        while process.poll() is None:
            rss = 0
            try:
                for p in [monitored, *monitored.children(recursive=True)]:
                    try:
                        rss += p.memory_info().rss
                    except psutil.Error:
                        pass
            except psutil.Error:
                pass
            peak = max(peak, rss)
            time.sleep(0.02)
        if process.returncode:
            raise RuntimeError(f"benchmark failed; inspect {token}.stderr.log")
    result = json.loads(result_file.read_text(encoding="utf-8"))
    result.update(
        wall_seconds_including_startup=time.perf_counter() - started,
        peak_rss_bytes_parent_and_children=peak,
        memory_sample_interval_ms=20,
    )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", nargs="+", type=int, default=[10000, 100000])
    parser.add_argument("--processes", nargs="+", type=int, default=[1, 2, 4, 8])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--embedding", help="explicitly cached sentence-transformers model directory")
    parser.add_argument("--workspace", type=Path, default=Path(".benchmark-runs"))
    parser.add_argument("--results", type=Path, default=Path("benchmarks/results/latest.json"))
    parser.add_argument("--case", type=Path)
    parser.add_argument("--result", type=Path)
    args = parser.parse_args()
    if args.case:
        result = execute_case(json.loads(args.case.read_text(encoding="utf-8")))
        args.result.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return
    workspace = args.workspace.resolve() / uuid.uuid4().hex
    workspace.mkdir(parents=True)
    metadata = [generate(workspace, count, args.seed) for count in args.sizes]
    cases = []
    if not args.generate_only:
        for count in args.sizes:
            path = str(workspace / f"synthetic-{count}.jsonl")
            for mode in ("full_array", "full_jsonl", "stream_jsonl", "chunk_jsonl"):
                cases.append({"experiment": "reading", "mode": mode, "path": path})
            cases.append(
                {
                    "experiment": "scaling",
                    "workers": 1,
                    "path": path,
                    "output": str(workspace / f"scale-{count}"),
                }
            )
        smallest = str(workspace / f"synthetic-{min(args.sizes)}.jsonl")
        for workers in args.processes:
            cases.append(
                {
                    "experiment": "parallel",
                    "workers": workers,
                    "path": smallest,
                    "output": str(workspace / f"parallel-{workers}"),
                }
            )
        for mode in ("raw", "normalized", "minhash"):
            cases.append({"experiment": "dedup", "mode": mode, "path": smallest, "limit": 2000})
        if args.embedding:
            cases.append(
                {
                    "experiment": "dedup",
                    "mode": "semantic",
                    "path": smallest,
                    "limit": 120,
                    "embedding": args.embedding,
                }
            )
        for threshold in (0.4, 0.7, 0.9):
            cases.append({"experiment": "quality_threshold", "threshold": threshold, "path": smallest})
    evidence = {
        "seed": args.seed,
        "python": sys.version,
        "system": platform.platform(),
        "source_tree_sha256": code_hash(),
        "cpu": platform.processor(),
        "logical_cpus": os.cpu_count(),
        "ram_bytes": psutil.virtual_memory().total,
        "dependencies": {
            name: importlib.metadata.version(name)
            for name in ("psutil", "ijson", "datasketch", "pyarrow", "numpy")
        },
        "data": metadata,
        "experiments": [],
        "limitations": [
            "Synthetic labels test selected definitions, not real-world training usefulness",
            "One run per case; timings are noisy and include file-system cache effects",
            "RSS is sampled and may double-count shared pages; million-row runs are not implied",
        ],
    }
    args.results.parent.mkdir(parents=True, exist_ok=True)
    for case in cases:
        print(case["experiment"], case.get("mode", case.get("workers", case.get("threshold"))), flush=True)
        result = isolated_case(case, workspace)
        if result["source_tree_sha256"] != evidence["source_tree_sha256"]:
            raise RuntimeError("source code changed during benchmark; rerun with a stable tree")
        evidence["experiments"].append(result)
        args.results.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    args.results.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(args.results, flush=True)


if __name__ == "__main__":
    main()
