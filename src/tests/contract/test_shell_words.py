"""Tests of shell_words(), which golden cases use to compare shell command lines."""

import pytest

from .shell_words import shell_words

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("command", "words"),
    [
        pytest.param(
            "  ./deploy   commit\t-m x ", ["./deploy", "commit", "-m", "x"], id="blanks"
        ),
        pytest.param(
            "./deploy --cost '$5' $5", ["./deploy", "--cost", "'$5'", "$5"], id="quotes"
        ),
        pytest.param(
            "-m 'Fix the  build' Fix the  build",
            ["-m", "'Fix the  build'", "Fix", "the", "build"],
            id="quoted-blanks",
        ),
        pytest.param(
            '--notes="Fix  it"now', ['--notes="Fix  it"now'], id="quotes-in-a-word"
        ),
        pytest.param("'a'b 'a' b", ["'a'b", "'a'", "b"], id="closing-quote"),
        pytest.param(
            r'a\ b "c \" d" e\\', [r"a\ b", r'"c \" d"', r"e\\"], id="backslashes"
        ),
        pytest.param("cd app&&make", ["cd", "app&&make"], id="operators"),
        pytest.param(
            "\n make \n\n make  test\n",
            ["make", "\n", "make", "test"],
            id="newlines",
        ),
        pytest.param("'line\n  two'", ["'line\n  two'"], id="quoted-newline"),
        pytest.param(" \t", [], id="empty"),
    ],
)
def test_shell_words_splits_at_blanks_outside_quotes(
    command: str, words: list[str]
) -> None:
    assert shell_words(command) == words


@pytest.mark.parametrize(
    ("command", "problem"),
    [
        pytest.param("echo 'it", "The quote ' isn't closed", id="single-quote"),
        pytest.param('echo "it', "The quote \" isn't closed", id="double-quote"),
        pytest.param("echo it\\", "ends with a backslash", id="backslash"),
        pytest.param('echo "it\\', "ends with a backslash", id="quoted-backslash"),
    ],
)
def test_shell_words_rejects_a_command_that_the_shell_cant_split(
    command: str, problem: str
) -> None:
    with pytest.raises(ValueError, match=problem):
        shell_words(command)
