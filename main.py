"""Compatibility entry point. New projects should use data-pipeline run."""

import sys


def main():
    if len(sys.argv) > 1 and sys.argv[1] in {"run", "analyze", "leakage", "synthesize", "fetch", "deliver"}:
        from data_pipeline.cli import main as command
    else:
        from data_pipeline.compat import main as command
    return command()


if __name__ == "__main__":
    raise SystemExit(main())
