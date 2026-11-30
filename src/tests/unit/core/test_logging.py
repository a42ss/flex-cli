import logging
import os
import re
import stat
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from flex_cli.core.logging import (
    LazyFileHandler,
    configure_logging,
    level_for,
    reset_logging,
)

pytestmark = pytest.mark.unit

# The timestamp of today's log format, "%Y-%m-%d %H:%M:%S".
TIMESTAMP = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"


@pytest.fixture(autouse=True)
def logger() -> Iterator[logging.Logger]:
    """The flex_cli logger, in its initial state before and after each test."""
    reset_logging()
    yield logging.getLogger("flex_cli")
    reset_logging()


def test_configure_logging_creates_nothing_until_a_record_is_logged(
    tmp_path: Path, logger: logging.Logger
) -> None:
    log_dir = tmp_path / "state" / "flex-cli" / "log"

    configure_logging(logging.INFO, log_dir)

    assert [handler.baseFilename for handler in _file_handlers(logger)] == [
        str(log_dir / "flex-cli.log")
    ]
    assert list(tmp_path.iterdir()) == []


def test_the_first_record_lands_in_flex_cli_log_in_the_log_dir(tmp_path: Path) -> None:
    log_dir = tmp_path / "state" / "flex-cli" / "log"
    configure_logging(logging.INFO, log_dir)

    logging.getLogger("flex_cli.core.example").info("loaded %d files", 3)

    assert [path.name for path in log_dir.iterdir()] == ["flex-cli.log"]
    text = (log_dir / "flex-cli.log").read_text("utf-8")
    assert re.fullmatch(
        rf"{TIMESTAMP} INFO     flex_cli\.core\.example: loaded 3 files\n", text
    ), text


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_the_log_dir_is_created_private(tmp_path: Path, logger: logging.Logger) -> None:
    # Records may contain command arguments. With the usual umask, a directory
    # created with the default mode would be readable by everyone.
    log_dir = tmp_path / "state" / "flex-cli" / "log"
    configure_logging(logging.INFO, log_dir)
    umask = os.umask(0o022)
    try:
        logger.error("deploy --password=secret failed")
    finally:
        os.umask(umask)

    assert oct(stat.S_IMODE(log_dir.stat().st_mode)) == "0o700"


def test_records_are_appended_to_an_existing_log_file(
    tmp_path: Path, logger: logging.Logger
) -> None:
    log_file = tmp_path / "flex-cli.log"
    log_file.write_text("previous run\n", encoding="utf-8")
    configure_logging(logging.INFO, tmp_path)

    logger.error("this run")

    lines = log_file.read_text("utf-8").splitlines()
    assert lines[0] == "previous run"
    assert re.fullmatch(rf"{TIMESTAMP} ERROR    flex_cli: this run", lines[1])


def test_records_below_the_level_create_nothing(
    tmp_path: Path, logger: logging.Logger
) -> None:
    configure_logging(logging.ERROR, tmp_path / "log")

    logger.info("not written")
    logger.warning("not written")

    assert not (tmp_path / "log").exists()


def test_the_level_applies_to_child_loggers_that_set_their_own_level(
    tmp_path: Path,
) -> None:
    child = logging.getLogger("flex_cli.core.chatty")
    child.setLevel(logging.DEBUG)
    try:
        configure_logging(logging.ERROR, tmp_path / "log")

        child.debug("not written")

        assert not (tmp_path / "log").exists()
    finally:
        child.setLevel(logging.NOTSET)


def test_configuring_twice_adds_one_handler(
    tmp_path: Path, logger: logging.Logger
) -> None:
    handlers_before = list(logger.handlers)

    configure_logging(logging.INFO, tmp_path / "first")
    configure_logging(logging.DEBUG, tmp_path / "second")

    assert len(logger.handlers) == len(handlers_before) + 1
    logger.debug("after the second call")
    assert (tmp_path / "second" / "flex-cli.log").is_file()
    assert not (tmp_path / "first").exists()


def test_configuring_again_closes_the_previous_log_file(
    tmp_path: Path, logger: logging.Logger
) -> None:
    configure_logging(logging.INFO, tmp_path / "first")
    logger.info("opens the first file")
    [first_handler] = _file_handlers(logger)

    configure_logging(logging.INFO, tmp_path / "second")

    assert first_handler not in logger.handlers
    assert first_handler.stream is None


def test_reset_logging_restores_the_initial_state(
    tmp_path: Path, logger: logging.Logger
) -> None:
    configure_logging(logging.DEBUG, tmp_path)
    logger.debug("opens the file")
    [handler] = _file_handlers(logger)

    reset_logging()

    assert logger.handlers == []
    assert logger.level == logging.NOTSET
    assert handler.stream is None


def test_configure_and_reset_keep_handlers_added_by_others(
    tmp_path: Path, logger: logging.Logger
) -> None:
    other = logging.NullHandler()
    logger.addHandler(other)
    try:
        configure_logging(logging.INFO, tmp_path / "first")
        configure_logging(logging.INFO, tmp_path / "second")
        assert other in logger.handlers

        reset_logging()

        assert logger.handlers == [other]
    finally:
        logger.removeHandler(other)


def test_text_that_cant_be_encoded_is_escaped(
    tmp_path: Path, logger: logging.Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(logging.INFO, tmp_path)

    logger.error("file name \udcff")

    text = (tmp_path / "flex-cli.log").read_text("utf-8")
    assert text.endswith("flex_cli: file name \\udcff\n")
    assert capsys.readouterr().err == ""


def test_a_log_dir_that_cant_be_created_is_reported_without_raising(
    tmp_path: Path,
    logger: logging.Logger,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(logging, "raiseExceptions", True)
    not_a_directory = tmp_path / "state"
    not_a_directory.write_text("", encoding="utf-8")
    configure_logging(logging.INFO, not_a_directory / "log")

    logger.error("lost")

    assert "--- Logging error ---" in capsys.readouterr().err
    assert not_a_directory.read_text("utf-8") == ""


@pytest.mark.parametrize(
    ("verbose", "debug", "level"),
    [
        pytest.param(False, False, logging.ERROR, id="default"),
        pytest.param(True, False, logging.INFO, id="-v"),
        pytest.param(False, True, logging.DEBUG, id="-d"),
        pytest.param(True, True, logging.DEBUG, id="-v -d"),
    ],
)
def test_level_for_the_verbose_and_debug_flags(
    verbose: bool, debug: bool, level: int
) -> None:
    assert level_for(verbose, debug) == level


def _file_handlers(logger: logging.Logger) -> list[LazyFileHandler]:
    return [h for h in logger.handlers if isinstance(h, LazyFileHandler)]
