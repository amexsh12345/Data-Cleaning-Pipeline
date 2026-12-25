import argparse
from pathlib import Path


def _validate_paths(parser, args):
    source_paths = {
        "--input": args.input,
        "--config": args.config,
    }
    for option, path in source_paths.items():
        if not path.exists():
            parser.error(f"{option} file does not exist: {path}")
        if not path.is_file():
            parser.error(f"{option} must point to a file: {path}")

    destination_paths = {
        "--output": args.output,
        "--report": args.report,
    }
    for option, path in destination_paths.items():
        if path.exists() and not path.is_file():
            parser.error(f"{option} must point to a file, not a directory: {path}")

    resolved_sources = {
        option: path.resolve()
        for option, path in source_paths.items()
    }
    resolved_destinations = {
        option: path.resolve()
        for option, path in destination_paths.items()
    }

    if resolved_destinations["--output"] == resolved_destinations["--report"]:
        parser.error("--output and --report must use different files")

    for destination_option, destination_path in resolved_destinations.items():
        for source_option, source_path in resolved_sources.items():
            if destination_path == source_path:
                parser.error(
                    f"{destination_option} must not overwrite {source_option}: "
                    f"{destination_paths[destination_option]}"
                )

    return args


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Clean JSONL training data"
    )

    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data") / "raw_data.jsonl",
        help="Path to the input JSONL file",
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output") / "clean_data.jsonl",
        help="Path for the cleaned JSONL output",
    )

    parser.add_argument(
        "--report",
        type=Path,
        default=Path("output") / "report.json",
        help="Path for the JSON cleaning report",
    )

    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config") / "config.yaml",
        help="Path to the YAML configuration file",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without writing cleaned data or report files",
    )

    parser.add_argument(
        "--dedup-by",
        choices=["id","text","id_or_text"],
        default="id_or_text",
        help="Choose the deduplication rule"
    )

    args = parser.parse_args(argv)
    return _validate_paths(parser, args)
