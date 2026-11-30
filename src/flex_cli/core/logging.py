"""Logging to a file that is created when the first record is written.

`configure_logging` attaches one handler to the `flex_cli` logger, the parent of the
`logging.getLogger(__name__)` loggers of the package. Nothing is created on disk before
a record is written (ADR-0007 rule 4, ADR-0008 rule 5).
"""

import logging
from io import TextIOWrapper
from pathlib import Path

from .paths import ensure_dir

LOGGER_NAME = "flex_cli"
LOG_FILE_NAME = "flex-cli.log"
LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class LazyFileHandler(logging.FileHandler):
    """A file handler that creates the file and its directory for the first record.

    The directory is created private (`ensure_dir`): records may contain command
    arguments.
    """

    def __init__(self, filename: Path) -> None:
        super().__init__(
            filename, encoding="utf-8", errors="backslashreplace", delay=True
        )

    def _open(self) -> TextIOWrapper:
        ensure_dir(Path(self.baseFilename).parent)
        return super()._open()

    def emit(self, record: logging.LogRecord) -> None:
        # FileHandler handles errors while writing, but not while opening the file.
        try:
            super().emit(record)
        except OSError:
            self.handleError(record)


def configure_logging(level: int, log_dir: Path) -> None:
    """Write the records of the `flex_cli` loggers at `level` or above to the log file.

    The file is `<log_dir>/flex-cli.log`. Configuring again replaces the handler.
    """
    logger = logging.getLogger(LOGGER_NAME)
    _remove_handlers(logger)
    handler = LazyFileHandler(log_dir / LOG_FILE_NAME)
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
    logger.addHandler(handler)
    logger.setLevel(level)


def level_for(verbose: bool, debug: bool) -> int:
    """Return the log level for the `-v` and `-d` flags (ADR-0009 F-22)."""
    if debug:
        return logging.DEBUG
    if verbose:
        return logging.INFO
    return logging.ERROR


def reset_logging() -> None:
    """Restore the initial state of the `flex_cli` logger, for tests.

    Removes and closes the handler of `configure_logging`, and resets the level.
    """
    logger = logging.getLogger(LOGGER_NAME)
    _remove_handlers(logger)
    logger.setLevel(logging.NOTSET)


def _remove_handlers(logger: logging.Logger) -> None:
    for handler in list(logger.handlers):
        if isinstance(handler, LazyFileHandler):
            logger.removeHandler(handler)
            handler.close()
