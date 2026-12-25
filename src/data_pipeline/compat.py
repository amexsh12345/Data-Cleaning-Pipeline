"""Original learning CLI contract, implemented through the transactional engine.

Compatibility reports retain keyword spellings and ID lists; use the new CLI for minimal audit payloads.
"""

from __future__ import annotations

from collections import Counter
import json
import logging
from pathlib import Path
import sqlite3
import tempfile

from .config import load_config
from .pipeline import run_pipeline
from .writers import atomic_json, delivered_records


def main(argv=None):
    from utils.args import parse_args
    from utils.cleaning import match_bad_words
    from utils.config_loader import load_config as legacy_config
    from utils.json_io import load_bad_words

    args = parse_args(argv)
    try:
        old = legacy_config(args.config)
        clean = old["cleaning"]
        words = load_bad_words(Path(clean["bad_words_path"]))
        with tempfile.TemporaryDirectory(prefix="data-pipeline-compat-") as temporary:
            c = load_config(
                overrides={
                    "input": [str(args.input.resolve())],
                    "output": temporary,
                    "required_fields": {"id": "str"},
                    "filters": {
                        "min_length": clean["min_length"],
                        "max_length": clean["max_length"],
                        "keywords": words,
                        "keyword_mode": clean["match_mode"],
                        "collapse_whitespace": clean["collapse_whitespace"],
                        "pii_action": "keep",
                    },
                    "deduplication": {"mode": "normalized" if args.dedup_by == "text" else args.dedup_by},
                    "reporting": {"include_rejected_payload": True, "review_per_stratum": 0},
                }
            )
            outcome = run_pipeline(c)
            report = outcome["report"]
            counts, bad_word_rejections, duplicate_ids, duplicate_texts = Counter(), [], set(), set()
            database = sqlite3.connect(Path(temporary) / "state.sqlite")
            database.row_factory = sqlite3.Row
            try:
                for row in database.execute("SELECT * FROM decisions ORDER BY seq"):
                    payload = json.loads(row["payload"]) if row["payload"] else {}
                    if row["status"] == "exact_duplicate":
                        representative = database.execute(
                            "SELECT payload FROM decisions WHERE uid=?", (row["representative"],)
                        ).fetchone()
                        prior = json.loads(representative[0])
                        same_id = payload.get("id") == prior.get("id")
                        same_text = payload.get("text") == prior.get("text")
                        counts[
                            "both" if same_id and same_text else "id_only" if same_id else "text_only"
                        ] += 1
                        if same_id:
                            duplicate_ids.add(payload["id"])
                        if same_text:
                            duplicate_texts.add(payload["text"])
                    if "keyword" in json.loads(row["reasons"]):
                        bad_word_rejections.append(
                            {
                                "id": payload["id"],
                                "matched_words": match_bad_words(payload["text"], words, clean["match_mode"]),
                            }
                        )
            finally:
                database.close()
            n, total, maximum = 0, 0, 0
            staged = Path(temporary) / "compat-clean.jsonl"
            with staged.open("w", encoding="utf-8", newline="\n") as handle:
                for record in delivered_records(temporary):
                    record.pop("_pipeline", None)
                    length = len(record["text"])
                    n, total, maximum = n + 1, total + length, max(maximum, length)
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            compatible = {
                "input_path": str(args.input),
                "parsed_record_count": report["parsed_records"],
                "parse_error_count": report["parse_failures"],
                "validation_error_count": report["validation_failures"],
                "valid_record_count": report["parsed_records"] - report["validation_failures"],
                "duplicate_record_count": report["exact_duplicates"],
                "duplicate_ids": sorted(duplicate_ids),
                "duplicate_texts": sorted(duplicate_texts),
                "final_record_count": n,
                "duplicate_deletion_counts": {k: counts[k] for k in ("id_only", "text_only", "both")},
                "bad_word_record_count": len(bad_word_rejections),
                "bad_word_rejections": bad_word_rejections,
                "match_mode": clean["match_mode"],
                "dedup_by": args.dedup_by,
                "profile": {
                    "record_count": n,
                    "average_text_length": total / n if n else None,
                    "maximum_text_length": maximum if n else None,
                },
            }
            if not args.dry_run:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                with (
                    staged.open(encoding="utf-8") as source,
                    args.output.open("w", encoding="utf-8") as target,
                ):
                    for line in source:
                        target.write(line)
                atomic_json(args.report, compatible)
        return 0
    except (ValueError, TypeError, KeyError, OSError, RuntimeError):
        logging.error("Legacy invocation failed; use data-pipeline run for the maintained interface")
        return 1
