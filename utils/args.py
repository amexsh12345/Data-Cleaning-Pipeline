import argparse
from pathlib import Path


def parse_args():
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
        help="Run without writing output files",
    )

    return parser.parse_args()