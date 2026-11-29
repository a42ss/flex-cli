import builtins
import logging
import unittest
from pathlib import Path

import pytest

from flex_cli.etc.env import params
from flex_framework.config.deployment import Deployment
from flex_framework.console.otput import CliResponse
from flex_framework.logger import Logger, LoggerFactory


def test_default_configuration_locations_are_separate_values() -> None:
    unittest.TestCase().assertEqual(
        params["configuration"]["locations"], ["SYS", "HOME", "CWD"]
    )


def test_logger_factory_uses_application_defaults_under_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    python_logger = logging.getLogger("application")
    original_handlers = python_logger.handlers[:]
    for handler in original_handlers:
        python_logger.removeHandler(handler)

    try:
        logger = LoggerFactory(Deployment({"logger": {}})).create()
        logger.info("logger output")
        log_file = tmp_path / ".flex-cli" / "log" / "application.log"

        test_case = unittest.TestCase()
        test_case.assertIsInstance(logger, Logger)
        test_case.assertIn("logger output", log_file.read_text())
    finally:
        for handler in python_logger.handlers[:]:
            python_logger.removeHandler(handler)
            handler.close()
        for handler in original_handlers:
            python_logger.addHandler(handler)


def test_cli_response_uses_sys_exit_without_builtin_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(builtins, "exit")

    with pytest.raises(SystemExit) as exception:
        CliResponse(3).send_response()

    unittest.TestCase().assertEqual(exception.value.code, 3)
