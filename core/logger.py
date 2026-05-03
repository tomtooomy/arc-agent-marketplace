"""Structured logger that writes to both console (rich) and a timestamped log file.
The log file is the artifact you upload to Xiaomi MiMo as terminal-log proof."""
from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path

from rich.logging import RichHandler

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

_run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
LOG_FILE = LOG_DIR / f"run_{_run_id}.log"

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(message)s",
    datefmt="[%X]",
    handlers=[
        RichHandler(rich_tracebacks=True, show_path=False, markup=True),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)

log = logging.getLogger("arc-marketplace")
log.info(f"Logging to {LOG_FILE}")
