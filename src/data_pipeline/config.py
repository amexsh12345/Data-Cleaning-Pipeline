"""Strict configuration with portable paths and explicit optional capabilities."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import hashlib
import json
import math
import re
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "input": ["examples/text.jsonl"],
    "output": "runs/demo",
    "schema": "pretrain",
    "field_mapping": {},
    "required_fields": {},
    "preserve_fields": True,
    "unicode_form": "NFKC",
    "encoding": "utf-8-sig",
    "workers": 1,
    "batch_size": 128,
    "max_pending": 2,
    "retries": 1,
    "shard_size": 10000,
    "output_format": "jsonl",
    "random_seed": 42,
    "resume": True,
    "filters": {
        "min_length": 1,
        "max_length": 100000,
        "strip_html": True,
        "collapse_whitespace": True,
        "keywords": [],
        "keyword_mode": "substring",
        "regex": [],
        "max_special_ratio": 1.0,
        "max_repetition_ratio": 1.0,
        "max_garbled_ratio": 0.1,
        "max_char_run": 100,
        "pii_action": "mark",
        "keyword_action": "filter",
        "regex_action": "filter",
        "quality_action": "filter",
        "length_action": "filter",
        "languages": [],
        "min_quality": 0.0,
        "domain_thresholds": {},
    },
    "deduplication": {
        "mode": "normalized",
        "backend": "sqlite",
        "keep": "first",
        "approximate": False,
        "threshold": 0.85,
        "num_perm": 128,
        "shingle_size": 3,
        "min_chars": 12,
        "semantic": False,
        "semantic_threshold": 0.95,
        "embedding_model": None,
    },
    "quality": {
        "language_backend": "heuristic",
        "ppl_model": None,
        "max_ppl": None,
        "clip_model": None,
        "min_clip": None,
        "classifier_model": None,
        "classifier_label": "LABEL_1",
        "min_classifier": None,
        "device": "cpu",
        "local_files_only": True,
        "model_revision": "main",
        "ppl_window": 256,
        "ppl_stride": 128,
    },
    "multimodal": {
        "validate_resources": False,
        "root": ".",
        "image_min_size": 1,
        "image_max_aspect": 100.0,
        "image_min_sharpness": 0.0,
        "audio_sample_rate": None,
        "max_duration": None,
    },
    "logging": {"level": "INFO", "path": None},
    "reporting": {"review_per_stratum": 10, "include_rejected_payload": False},
}


def _merge(target: dict, updates: dict, path: str = "") -> None:
    for key, value in updates.items():
        if key not in target:
            raise ValueError(f"unknown configuration: {path}{key}")
        if isinstance(target[key], dict) and isinstance(value, dict) and target[key]:
            _merge(target[key], value, f"{path}{key}.")
        else:
            target[key] = value


def load_config(path: str | Path | None = None, overrides: dict | None = None) -> dict:
    """Paths in a config are relative to its parent; CLI paths are relative to cwd."""
    config = deepcopy(DEFAULTS)
    base = Path.cwd()
    if path:
        path = Path(path).resolve()
        base = path.parent
        content = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(content, dict):
            raise ValueError("configuration must be a mapping")
        _merge(config, content)
    if isinstance(config["input"], str):
        config["input"] = [config["input"]]
    if not isinstance(config["input"], list) or not config["input"]:
        raise ValueError("input must be a nonempty list")
    config["input"] = [str((base / p).resolve()) for p in config["input"]]
    config["output"] = str((base / config["output"]).resolve())
    config["multimodal"]["root"] = str((base / config["multimodal"]["root"]).resolve())
    if config["logging"]["path"]:
        config["logging"]["path"] = str((base / config["logging"]["path"]).resolve())
    if overrides:
        _merge(config, {k: v for k, v in overrides.items() if v is not None})
    validate(config)
    log_path = config["logging"].get("path")
    if log_path:
        log = Path(log_path).resolve()
        protected = {Path(p).resolve() for p in config["input"] if Path(p).is_file()}
        if path:
            protected.add(Path(path).resolve())
        destination = Path(config["output"]).resolve()
        protected.update(destination / p for p in ("manifest.json", "state.sqlite", ".run.lock"))
        inside_source = any(
            Path(p).is_dir()
            and Path(p).resolve() in log.parents
            and log.suffix.lower() in {".json", ".jsonl", ".parquet"}
            for p in config["input"]
        )
        if log in protected or destination / "deliveries" in log.parents or inside_source:
            raise ValueError("logging path conflicts with input, configuration or delivery state")
    return config


def validate(c: dict) -> None:
    for key in (
        "filters",
        "deduplication",
        "quality",
        "logging",
        "reporting",
        "multimodal",
        "field_mapping",
        "required_fields",
    ):
        if not isinstance(c[key], dict):
            raise ValueError(f"{key} must be a mapping")
    for key in ("schema", "output", "encoding", "unicode_form"):
        if not isinstance(c[key], str) or not c[key]:
            raise ValueError(f"{key} must be a nonempty string")
    if not isinstance(c["input"], list) or not c["input"] or any(not isinstance(p, str) for p in c["input"]):
        raise ValueError("input must be a nonempty string list")
    if any(not isinstance(k, str) or not isinstance(v, str) for k, v in c["field_mapping"].items()):
        raise ValueError("field_mapping must map strings to strings")
    if any(v not in {"str", "int", "float", "list", "dict", "bool"} for v in c["required_fields"].values()):
        raise ValueError("unsupported required_fields type")
    for name in ("workers", "batch_size", "max_pending", "shard_size"):
        if type(c[name]) is not int or c[name] < 1:
            raise ValueError(f"{name} must be a positive integer")
    if type(c["retries"]) is not int or c["retries"] < 0:
        raise ValueError("retries must be a nonnegative integer")
    if type(c["random_seed"]) is not int or not 0 <= c["random_seed"] < 2**32:
        raise ValueError("random_seed must be a uint32 integer")
    for key in ("resume", "preserve_fields"):
        if type(c[key]) is not bool:
            raise ValueError(f"{key} must be boolean")
    if c["schema"] not in {"pretrain", "sft", "image_text", "document_qa", "multimodal", "robotics"}:
        raise ValueError("unsupported schema")
    if c["unicode_form"] not in {"NFC", "NFKC", "NFD", "NFKD"}:
        raise ValueError("unsupported Unicode normalization")
    if c["output_format"] not in {"jsonl", "parquet"}:
        raise ValueError("unsupported output format")
    f, d, q = c["filters"], c["deduplication"], c["quality"]
    for name in ("keywords", "regex", "languages"):
        if not isinstance(f[name], list) or any(not isinstance(v, str) or not v for v in f[name]):
            raise ValueError(f"{name} must be a list of nonempty strings")
    if f["keyword_mode"] not in {"substring", "word"}:
        raise ValueError("unsupported keyword mode")
    for group, names in (
        (f, ("strip_html", "collapse_whitespace")),
        (d, ("approximate", "semantic")),
        (q, ("local_files_only",)),
        (c["multimodal"], ("validate_resources",)),
        (c["reporting"], ("include_rejected_payload",)),
    ):
        if any(type(group[name]) is not bool for name in names):
            raise ValueError("configuration boolean has invalid type")
    if any(type(f[k]) is not int for k in ("min_length", "max_length", "max_char_run")):
        raise ValueError("lengths must be integers")
    if f["min_length"] < 0 or f["max_length"] < f["min_length"] or f["max_char_run"] < 1:
        raise ValueError("invalid length range")
    for k in ("pii_action", "keyword_action", "regex_action", "quality_action", "length_action"):
        if f[k] not in {"keep", "mark", "filter", "quarantine"}:
            raise ValueError(f"unsupported {k}")
    for pattern in f["regex"]:
        re.compile(pattern)
    for key in ("max_special_ratio", "max_repetition_ratio", "max_garbled_ratio", "min_quality"):
        if isinstance(f[key], bool) or not isinstance(f[key], (int, float)) or not 0 <= f[key] <= 1:
            raise ValueError(f"{key} must be in [0,1]")
    for domain, threshold in f["domain_thresholds"].items():
        if not isinstance(domain, str) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 1:
            raise ValueError("invalid domain threshold")
    if d["mode"] not in {"none", "id", "raw", "normalized", "id_or_text", "fingerprint"}:
        raise ValueError("unsupported dedup mode")
    if d["backend"] not in {"memory", "sqlite"} or d["keep"] not in {"first", "last"}:
        raise ValueError("invalid dedup backend or keep policy")
    for key in ("threshold", "semantic_threshold"):
        if not isinstance(d[key], (int, float)) or not 0 < d[key] <= 1:
            raise ValueError(f"{key} must be in (0,1]")
    if type(d["num_perm"]) is not int or d["num_perm"] < 16 or d["shingle_size"] < 1 or d["min_chars"] < 1:
        raise ValueError("invalid MinHash parameters")
    if d["keep"] == "last" and (d["approximate"] or d["semantic"]):
        raise ValueError("last policy is supported for exact deduplication only")
    if d["semantic"] and not d["embedding_model"]:
        raise ValueError("semantic dedup requires embedding_model")
    if q["language_backend"] not in {"heuristic", "langid"}:
        raise ValueError("unsupported language backend")
    for threshold, model in (
        ("max_ppl", "ppl_model"),
        ("min_clip", "clip_model"),
        ("min_classifier", "classifier_model"),
    ):
        if q[threshold] is not None and not q[model]:
            raise ValueError(f"{threshold} requires {model}")
    if q["clip_model"] and c["schema"] != "image_text":
        raise ValueError("CLIP scoring requires image_text schema")
    if q["ppl_window"] < 2 or not 1 <= q["ppl_stride"] < q["ppl_window"]:
        raise ValueError("PPL requires 1 <= stride < window")
    for name in ("max_ppl", "min_clip", "min_classifier"):
        value = q[name]
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
        ):
            raise ValueError("model threshold must be finite")
    if q["max_ppl"] is not None and q["max_ppl"] <= 0:
        raise ValueError("max_ppl must be positive")
    if q["min_clip"] is not None and not -1 <= q["min_clip"] <= 1:
        raise ValueError("min_clip must be in [-1,1]")
    if q["min_classifier"] is not None and not 0 <= q["min_classifier"] <= 1:
        raise ValueError("min_classifier must be in [0,1]")
    if c["logging"]["level"] not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ValueError("invalid logging level")
    if type(c["reporting"]["review_per_stratum"]) is not int or c["reporting"]["review_per_stratum"] < 0:
        raise ValueError("review_per_stratum must be nonnegative")


def fingerprint(config: dict) -> str:
    """Execution tuning and input additions do not change the processing contract."""
    contract = {
        k: v
        for k, v in config.items()
        if k
        not in {"input", "output", "workers", "max_pending", "batch_size", "retries", "resume", "logging"}
    }
    return hashlib.sha256(json.dumps(contract, sort_keys=True).encode()).hexdigest()
