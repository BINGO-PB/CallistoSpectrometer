"""Infra de logging compartilhada do projeto."""

import logging
import sys
from pathlib import Path

logger = logging.getLogger("callisto")
logger.setLevel(logging.INFO)
_handler = logging.StreamHandler(sys.stderr)
_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s: %(message)s"))
if not logger.handlers:
    logger.addHandler(_handler)


def set_debug(enabled: bool) -> None:
    logger.setLevel(logging.DEBUG if enabled else logging.INFO)


def logprintf(level: int, fmt: str, *args: object) -> None:
    """Log ``fmt`` applying printf-style substitution only when needed.

    The legacy C daemon always calls ``logprintf(level, msg, extra)``, so a
    literal ``None`` is frequently passed as the third argument for messages
    without placeholders. Applying ``%`` to such a message raises
    ``TypeError: not all arguments converted during string formatting`` and
    used to mask real results (e.g. the serial handshake outcome), therefore
    the substitution is guarded.
    """

    msg = fmt
    if args:
        try:
            msg = fmt % args
        except (TypeError, ValueError):
            msg = fmt if args == (None,) else f"{fmt} {' '.join(map(str, args))}"
    if level == 0:
        logger.error(msg)
    elif level == 1:
        logger.warning(msg)
    elif level == 2:
        logger.info(msg)
    elif level == 3:
        logger.debug(msg)
    else:
        logger.info(msg)


def setup_file_logging(logdir: str, log_filename: str = "callisto.log") -> str:
    log_path = Path(logdir)
    log_path.mkdir(parents=True, exist_ok=True)
    if not log_path.is_dir():
        raise PermissionError(f"Cannot write to log directory: {logdir}")

    logfile = log_path / log_filename
    fh = logging.FileHandler(logfile)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s: %(message)s"))
    logger.addHandler(fh)
    return str(logfile)
