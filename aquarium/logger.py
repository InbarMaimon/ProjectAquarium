import os
from os.path import join as join_path
import sys
import logging
from pathlib import Path
from aquarium import config as cfg

logging.Formatter.default_msec_format = '%s:%03d'   # global effect at import time!

def log(session_dir: Path|str, log_fn="session.log", debug_mode=False):
    """Generate a per session log file.
    """
    # Setting our own narrative logger
    if isinstance(session_dir, Path):
        session_dir.mkdir(parents=True, exist_ok=True)
        log_path = session_dir / log_fn
    elif isinstance(session_dir, str):
        os.makedirs(session_dir, exist_ok=True)
        log_path = join_path(session_dir, log_fn)
    else:
        raise ValueError("session_dir must be either a Path object or a string.")
    logging.basicConfig(
        level=(logging.DEBUG if debug_mode else logging.INFO),
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_path),
            # logging.StreamHandler(sys.stdout),
        ]
    )

    return logging.getLogger(cfg.LOG_NAME)
