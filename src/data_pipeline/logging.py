"""Metadata-only console and optional rotating-file logging."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def configure_logging(config: dict) -> None:
    handlers = [logging.StreamHandler()]
    if config.get("path"):
        path = Path(config["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(path, maxBytes=2_000_000, backupCount=2, encoding="utf-8"))
    logging.basicConfig(
        level=config["level"], format="%(asctime)s %(levelname)s %(message)s", handlers=handlers, force=True
    )
