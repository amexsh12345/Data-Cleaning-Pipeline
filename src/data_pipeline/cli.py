"""Command-line entry points. Paid generation always requires an explicit opt-in."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys

from .config import load_config


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="LLM Data Cleaning & Quality Evaluation Pipeline")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="clean local inputs and publish a consistent dataset snapshot")
    run.add_argument("--config", type=Path)
    run.add_argument("--input", nargs="+")
    run.add_argument("--output", type=Path)
    for key in ("workers", "batch-size", "shard-size", "random-seed"):
        run.add_argument("--" + key, type=int)
    run.add_argument("--schema")
    run.add_argument("--no-resume", action="store_true")
    run.add_argument("--dry-run", action="store_true", help="validate configuration and discover inputs only")
    analyze = sub.add_parser("analyze", help="query published audit with DuckDB")
    analyze.add_argument("outputs", nargs="+", type=Path)
    analyze.add_argument("--sql", type=Path)
    leakage = sub.add_parser("leakage", help="check cross-split exact and MinHash overlap")
    leakage.add_argument("input", type=Path)
    leakage.add_argument("--output", type=Path, required=True)
    leakage.add_argument("--threshold", type=float, default=0.85)
    synth = sub.add_parser("synthesize", help="resumable structured synthetic generation")
    synth.add_argument("--input", required=True, type=Path)
    synth.add_argument("--output", required=True, type=Path)
    synth.add_argument("--provider", choices=["mock", "deepseek", "qwen"], default="mock")
    synth.add_argument("--model")
    synth.add_argument(
        "--task",
        choices=["document_qa", "sft", "rewrite", "expand", "augment", "image_caption", "vqa"],
        default="document_qa",
    )
    synth.add_argument("--allow-paid", action="store_true")
    synth.add_argument("--max-requests", type=int, default=20)
    synth.add_argument("--max-tokens", type=int, default=256)
    synth.add_argument("--requests-per-minute", type=float, default=60)
    synth.add_argument("--timeout", type=float, default=30)
    synth.add_argument("--price-per-million", type=float, default=0)
    fetch = sub.add_parser("fetch", help="bounded download of an explicitly licensed source")
    fetch.add_argument("--provider", choices=["hf", "modelscope", "api", "kaggle"], required=True)
    fetch.add_argument("--dataset", required=True)
    fetch.add_argument("--license", required=True)
    fetch.add_argument("--revision", required=True)
    fetch.add_argument("--output", required=True, type=Path)
    fetch.add_argument("--limit", type=int, default=100)
    fetch.add_argument("--split", default="train")
    fetch.add_argument("--max-bytes", type=int, default=10_000_000)
    fetch.add_argument("--max-download-bytes", type=int, default=50_000_000)
    deliver = sub.add_parser("deliver", help="copy a manifest-selected snapshot locally or to HDFS")
    deliver.add_argument("--output", required=True, type=Path)
    deliver.add_argument("--destination", required=True)
    deliver.add_argument("--hdfs", action="store_true")
    deliver.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.command == "run":
            from .pipeline import run_pipeline

            overrides = {
                k: getattr(args, k) for k in ("workers", "batch_size", "shard_size", "random_seed", "schema")
            }
            if args.input:
                overrides["input"] = [str(Path(p).resolve()) for p in args.input]
            if args.output:
                overrides["output"] = str(args.output.resolve())
            if args.no_resume:
                overrides["resume"] = False
            config = load_config(args.config, overrides)
            from .logging import configure_logging

            configure_logging(config["logging"])
            if args.dry_run:
                from .readers import discover

                result = {"input_files": len(discover(config["input"])), "validated": True}
            else:
                result = run_pipeline(config)["report"]
        elif args.command == "analyze":
            from .evaluation import analyze_outputs

            result = analyze_outputs(args.outputs, args.sql.read_text(encoding="utf-8") if args.sql else None)
        elif args.command == "leakage":
            from .evaluation import split_leakage
            from .readers import read_records

            records = [r.payload for r in read_records(args.input, args.input.name) if not r.error]
            result = split_leakage(records, threshold=args.threshold)
            from .writers import atomic_json

            args.output.parent.mkdir(parents=True, exist_ok=True)
            atomic_json(args.output, result)
        elif args.command == "synthesize":
            from .synthesis import generate_file

            result = generate_file(
                args.input,
                args.output,
                provider=args.provider,
                model=args.model,
                task=args.task,
                allow_paid=args.allow_paid,
                max_requests=args.max_requests,
                max_tokens=args.max_tokens,
                rpm=args.requests_per_minute,
                timeout=args.timeout,
                price_per_million=args.price_per_million,
            )
        elif args.command == "fetch":
            from .sources import fetch_source

            result = fetch_source(
                args.provider,
                args.dataset,
                args.output,
                license_name=args.license,
                revision=args.revision,
                limit=args.limit,
                split=args.split,
                max_bytes=args.max_bytes,
                max_download_bytes=args.max_download_bytes,
            )
        else:
            from .delivery import deliver_snapshot

            result = deliver_snapshot(args.output, args.destination, hdfs=args.hdfs, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, ImportError) as error:
        # Do not echo exceptions containing source records, prompts, tokens or URLs with credentials.
        logging.error(
            "Operation failed (%s). Check configuration, dependencies and documented constraints.",
            type(error).__name__,
        )
        return 1
    except KeyboardInterrupt:
        logging.warning("Interrupted; committed batches can be resumed")
        return 130


if __name__ == "__main__":
    sys.exit(main())
