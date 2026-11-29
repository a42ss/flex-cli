import sys
from unittest import TestCase

import pytest

from flex_framework.console.input import Input


def test_input_constructor_returns_singleton(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(Input, "instance", raising=False)
    monkeypatch.setattr(sys, "argv", ["flex-cli"])

    try:
        first = Input()
        second = Input({"add_help": True})

        TestCase().assertIs(first, second)
    finally:
        if hasattr(Input, "instance"):
            del Input.instance
