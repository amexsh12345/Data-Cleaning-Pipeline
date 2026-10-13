import logging
from pathlib import Path
def setup_logging(level_name,log_path):
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(level_name, str):
        raise TypeError("Logging level must be a string")
    normalized_level = level_name.upper()
    log_levels = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }
    if normalized_level not in log_levels:
        raise ValueError(
            f"Invalid logging level: {level_name}"
        )
    console_handler=logging.StreamHandler()

    file_handler=logging.FileHandler(
        log_path,encoding="utf-8"
    )
    logging.basicConfig(level=log_levels[normalized_level],
                        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
                        handlers=[
                            console_handler,
                            file_handler
                        ],
                        force=True
                        )
