import io
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pyfiglet import Figlet

from lcli.app import App
from lcli.app_mode.interactive import LcliPrompt
from lcli.config import CommandsConfig


class BannerApp(App):
    def __init__(
        self, app_path: str, cwd: str, executable_name: str, init_params: dict
    ) -> None:
        self._config_object = CommandsConfig(
            {"app_code": "demo", "app_space_separator": "", "figlet_font": "standard"}
        )
        self.__ = SimpleNamespace(red=lambda text: text)

    def get_app_code(self) -> str:
        return "demo"


def test_interactive_mode_renders_pyfiglet_banner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = io.StringIO()
    monkeypatch.setattr(LcliPrompt, "refresh_prompt", lambda self: None)
    clear_screen = Mock()
    monkeypatch.setattr("lcli.app_mode.interactive.subprocess.run", clear_screen)

    prompt = LcliPrompt(BannerApp("", "", "", {}), stdout=output)
    prompt.do_clear_screen()

    assert clear_screen.call_count == 2
    assert clear_screen.call_args.args == (["clear"],)
    assert clear_screen.call_args.kwargs == {"check": False}
    expected_banner = Figlet(width=1000, font="standard").renderText("DEMO")
    unittest.TestCase().assertIn(expected_banner, output.getvalue())
