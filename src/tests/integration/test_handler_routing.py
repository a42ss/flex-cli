import copy
import logging
import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import flex_cli
from flex_cli.application.flex_cli import FlexCli
from flex_cli.etc.env import params
from flex_cli.handler.bash import BashEmulator
from flex_cli.handler.shell_proxy import ShellProxy
from flex_cli.handler.standalone_executable import StandaloneExecutable
from flex_framework.application import ApplicationBootstrap
from flex_framework.config import ConfigException
from flex_framework.console.handler import (
    DebugHandler,
    HandlerException,
    HandlerPath,
    HandlerRouter,
    HandlerRouterFactory,
)
from flex_framework.console.otput import CliResponse
from flex_framework.exceptions import (
    FlexException,
    GeneralException,
    UnexpectedException,
)

pytestmark = pytest.mark.integration

LOGGER_NAMES = ("application", "debug", "profiler")
DEBUG_HANDLER = "flex_framework.console.handler.DebugHandler"
UNEXPECTED_ERROR = "Unexpected error, please check the application log for more details"
REMOVE = object()


class ExitCodeError(FlexException):
    exit_code = 42


def _params(overrides: dict[str, object]) -> dict[str, object]:
    """Copy flex_cli.etc.env.params with top-level overrides; REMOVE deletes a key."""
    # The "di" section holds modules, which can't be deep-copied; it's never mutated.
    configuration = copy.deepcopy({k: v for k, v in params.items() if k != "di"})
    configuration["di"] = params["di"]
    for key, value in overrides.items():
        if value is REMOVE:
            del configuration[key]
        else:
            configuration[key] = value
    return configuration


@pytest.fixture
def bootstrap(
    isolated_home: Path,
    argv: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[..., ApplicationBootstrap]]:
    """Return ``create(*arguments, **overrides)``, bootstrapping the flex-cli graph."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    loggers = [logging.getLogger(name) for name in LOGGER_NAMES]
    original_handlers = [list(logger.handlers) for logger in loggers]

    def create(*arguments: str, **overrides: object) -> ApplicationBootstrap:
        argv("flex-cli", *arguments)
        return ApplicationBootstrap.create(os.getcwd(), _params(overrides))

    yield create
    for logger, handlers in zip(loggers, original_handlers, strict=True):
        for handler in [h for h in logger.handlers if h not in handlers]:
            logger.removeHandler(handler)
            handler.close()


@pytest.fixture
def router(
    bootstrap: Callable[..., ApplicationBootstrap],
) -> Callable[..., HandlerRouter]:
    def create(**overrides: object) -> HandlerRouter:
        bootstrap(**overrides)
        return HandlerRouterFactory().create(HandlerRouter)

    return create


@pytest.fixture
def launch(
    bootstrap: Callable[..., ApplicationBootstrap],
    capsys: pytest.CaptureFixture[str],
) -> Callable[..., tuple[object, str]]:
    """Return ``run(*arguments, **overrides)``: the exit code and printed output."""

    def run(*arguments: str, **overrides: object) -> tuple[object, str]:
        application = bootstrap(*arguments, **overrides).create_application(FlexCli)
        response = application.launch()
        with pytest.raises(SystemExit) as exit_info:
            response.send_response()
        return exit_info.value.code, capsys.readouterr().out

    return run


def _application_log(home: Path) -> str:
    return (home / ".flex-cli" / "log" / "application.log").read_text(encoding="utf-8")


# HandlerRouter.find


@pytest.mark.parametrize(
    ("path", "handler_class"),
    [
        ("flex/bash/emulator", BashEmulator),
        ("flex/bash/proxy", ShellProxy),
        ("flex/bash/standalone", StandaloneExecutable),
    ],
)
def test_find_returns_the_configured_handler(
    router: Callable[..., HandlerRouter], path: str, handler_class: type
) -> None:
    handler_router = router()

    handler = handler_router.find(handler_router.create_handler_path(path))

    assert type(handler) is handler_class


@pytest.mark.parametrize(
    "path",
    [
        ("default",),
        (),
        ("missing",),
        ("flex", "missing"),
        ("flex", "bash", "emulator", "extra"),
    ],
)
def test_find_falls_back_to_the_default_handler(
    router: Callable[..., HandlerRouter], path: tuple[str, ...]
) -> None:
    handler = router().find(HandlerPath(path))

    assert type(handler) is BashEmulator


@pytest.mark.parametrize(
    ("overrides", "path", "cause"),
    [
        (
            {},
            ("flex", "bash"),
            "Unable to find the handler path in the configuration: ('flex', 'bash')",
        ),
        (
            {"handlers": ["not", "a", "mapping"]},
            ("x",),
            "Invalid handler configuration",
        ),
        (
            {"handlers": {"x": 5}},
            ("x",),
            "Unable to find the handler path in the configuration: ('x',)",
        ),
        (
            {"handlers": {"x": "flex_cli.handler.missing.Nothing"}},
            ("x",),
            "Invalid handler for: flex_cli.handler.missing.Nothing",
        ),
        (
            {"handlers": {"x": "flex_framework.console.handler.Handler"}},
            ("x",),
            "Unable to find a handler for: flex_framework.console.handler.Handler",
        ),
    ],
)
def test_find_raises_general_exception_for_invalid_configuration(
    router: Callable[..., HandlerRouter],
    isolated_home: Path,
    overrides: dict[str, object],
    path: tuple[str, ...],
    cause: str,
) -> None:
    with pytest.raises(GeneralException) as raised:
        router(**overrides).find(HandlerPath(path))

    assert raised.value.error_code == 1
    assert raised.value.exit_code == 254
    assert raised.value.get_message() == "Unable to find the requested handler"
    handler_error = raised.value.__cause__
    assert isinstance(handler_error, HandlerException)
    assert handler_error.error_code == 3000
    assert handler_error.get_message() == cause
    assert "HandlerException" in _application_log(isolated_home)


@pytest.mark.parametrize(
    ("default_handler", "error", "error_code", "message"),
    [
        (
            None,
            HandlerException,
            3000,
            "There is not handler that could execute the current command.",
        ),
        (
            "flex_cli.handler.missing.Nothing",
            HandlerException,
            3000,
            "Invalid handler for: flex_cli.handler.missing.Nothing",
        ),
        (
            REMOVE,
            ConfigException,
            1000,
            'Requested config path not found "default_handler". '
            'The full path was: "default_handler".',
        ),
    ],
)
def test_default_handler_errors_escape_find_unwrapped(
    router: Callable[..., HandlerRouter],
    default_handler: object,
    error: type[FlexException],
    error_code: int,
    message: str,
) -> None:
    with pytest.raises(error) as raised:
        router(default_handler=default_handler).find(HandlerPath(("default",)))

    assert raised.value.error_code == error_code
    assert raised.value.get_message() == message


def test_find_lets_a_missing_handlers_setting_escape(
    router: Callable[..., HandlerRouter],
) -> None:
    # Finding: find() maps only HandlerException; this ConfigException escapes.
    with pytest.raises(ConfigException) as raised:
        router(handlers=REMOVE).find(HandlerPath(("flex", "bash", "emulator")))

    assert raised.value.error_code == 1000


@pytest.mark.xfail(
    raises=TypeError,
    strict=True,
    reason="Finding: the error message concatenates a non-str handler to a str",
)
def test_a_default_handler_that_is_not_a_string_raises_handler_exception(
    router: Callable[..., HandlerRouter],
) -> None:
    with pytest.raises(HandlerException) as raised:
        router(default_handler=DebugHandler).find(HandlerPath(("default",)))

    assert raised.value.error_code == 3000


# FlexCli.launch


def test_launch_prints_the_version(launch: Callable[..., tuple[object, str]]) -> None:
    assert launch("--version") == (0, f"flex-cli {flex_cli.__version__}\n")


def test_launch_returns_the_response_of_the_default_handler(
    launch: Callable[..., tuple[object, str]],
) -> None:
    assert launch(default_handler=DEBUG_HANDLER) == (0, "Debug handler\n")


def test_launch_uses_the_handler_argument(
    launch: Callable[..., tuple[object, str]],
) -> None:
    result = launch(
        "-handler", "test/debug", handlers={"test": {"debug": DEBUG_HANDLER}}
    )

    assert result == (0, "Debug handler\n")


@pytest.mark.parametrize(
    ("error", "exit_code", "message"),
    [
        (ExitCodeError("custom failure"), 42, "custom failure"),
        (GeneralException("general failure"), 254, "general failure"),
        (UnexpectedException("hidden details"), 255, UNEXPECTED_ERROR),
        (RuntimeError("hidden details"), 254, UNEXPECTED_ERROR),
    ],
)
def test_launch_maps_handler_exceptions_to_exit_codes(
    launch: Callable[..., tuple[object, str]],
    isolated_home: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    exit_code: int,
    message: str,
) -> None:
    def fail(handler: DebugHandler) -> CliResponse:
        raise error

    monkeypatch.setattr(DebugHandler, "handle", fail)

    assert launch(default_handler=DEBUG_HANDLER) == (exit_code, message + "\n")
    assert type(error).__name__ in _application_log(isolated_home)


def test_launch_maps_a_routing_failure_to_exit_code_254(
    launch: Callable[..., tuple[object, str]],
) -> None:
    assert launch("-handler", "flex/bash") == (
        254,
        "Unable to find the requested handler\n",
    )


@pytest.mark.parametrize(
    ("arguments", "overrides", "message"),
    [
        (
            ("-handler", "debug"),
            {"handlers": {"debug": "flex_cli.handler.debug.DebugHandler"}},
            'The method "handle" is not implemented.',
        ),
        (
            ("-handler", "flex/bash/proxy"),
            {"handlers": REMOVE},
            'Requested config path not found "handlers". '
            'The full path was: "handlers".',
        ),
    ],
)
def test_launch_exits_with_success_for_flex_exceptions_without_an_exit_code(
    launch: Callable[..., tuple[object, str]],
    arguments: tuple[str, ...],
    overrides: dict[str, object],
    message: str,
) -> None:
    # Finding: FlexException subclasses inherit exit_code 0, so these failures exit 0.
    assert launch(*arguments, **overrides) == (0, message + "\n")
