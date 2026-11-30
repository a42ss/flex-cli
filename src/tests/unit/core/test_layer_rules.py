"""In the five layers, only core/process.py may start processes (ADR-0006)."""

import ast
import textwrap
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

import pytest

pytestmark = pytest.mark.unit

FLEX_CLI = Path(__file__).parents[3] / "flex_cli"
LAYERS = ["core", "commands", "plugins", "shell", "ui"]
# The only exception: the process runner imports subprocess.
ALLOWED = {(Path("core/process.py"), "import subprocess")}
OS_FUNCTIONS = {"system", "popen"}


class Finding(NamedTuple):
    path: Path
    line: int
    rule: str

    def __str__(self) -> str:
        return f"{self.path.as_posix()}:{self.line}: {self.rule}"


def scan(root: Path, directories: Sequence[str]) -> list[Finding]:
    """Find process-starting code in the Python files below `root / directory`.

    Reports `import subprocess` (any import of the module), `os.system`, `os.popen`
    and `shell=True`, sorted, with paths relative to `root`.
    """
    findings = []
    for directory in directories:
        for path in (root / directory).rglob("*.py"):
            tree = ast.parse(path.read_bytes(), filename=str(path))
            relative_path = path.relative_to(root)
            findings += [Finding(relative_path, *found) for found in _find(tree)]
    return sorted(findings)


def _find(tree: ast.AST) -> Iterator[tuple[int, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.partition(".")[0] == "subprocess":
                    yield node.lineno, "import subprocess"
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.partition(".")[0] == "subprocess":
                yield node.lineno, "import subprocess"
            elif node.module == "os":
                for alias in node.names:
                    if alias.name in OS_FUNCTIONS:
                        yield node.lineno, f"os.{alias.name}"
        elif (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "os"
            and node.attr in OS_FUNCTIONS
        ):
            yield node.lineno, f"os.{node.attr}"
        elif (
            isinstance(node, ast.keyword)
            and node.arg == "shell"
            and isinstance(node.value, ast.Constant)
            and node.value.value is True
        ):
            yield node.lineno, "shell=True"


def _write(path: Path, code: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(code), encoding="utf-8")


def test_only_core_process_starts_processes_in_the_layers() -> None:
    findings = scan(FLEX_CLI, LAYERS)

    assert [str(f) for f in findings if (f.path, f.rule) not in ALLOWED] == []


def test_the_scan_of_the_layers_finds_the_process_runner() -> None:
    findings = scan(FLEX_CLI, LAYERS)

    assert {(f.path, f.rule) for f in findings} == ALLOWED


def test_scan_reports_every_rule(tmp_path: Path) -> None:
    _write(
        tmp_path / "layer" / "starts.py",
        """\
        import os
        import subprocess
        import subprocess as sp
        from subprocess import run
        from os import popen, system

        os.system("ls")
        os.popen("ls")
        run("ls", shell=True)
        """,
    )

    assert [str(finding) for finding in scan(tmp_path, ["layer"])] == [
        "layer/starts.py:2: import subprocess",
        "layer/starts.py:3: import subprocess",
        "layer/starts.py:4: import subprocess",
        "layer/starts.py:5: os.popen",
        "layer/starts.py:5: os.system",
        "layer/starts.py:7: os.system",
        "layer/starts.py:8: os.popen",
        "layer/starts.py:9: shell=True",
    ]


def test_scan_ignores_code_that_starts_no_process(tmp_path: Path) -> None:
    _write(
        tmp_path / "layer" / "runs.py",
        '''\
        """Mentions subprocess, os.system and shell=True only in text."""
        import os
        from .process import run, run_shell

        run(["ls", os.getcwd()], capture=True)
        run_shell("ls", shell="bash")
        print("done", flush=True)
        f(shell=False)
        ''',
    )

    assert scan(tmp_path, ["layer"]) == []


def test_scan_covers_subpackages_of_the_given_directories_only(tmp_path: Path) -> None:
    _write(tmp_path / "layer" / "sub" / "deep.py", "import subprocess\n")
    _write(tmp_path / "other" / "legacy.py", "import subprocess\n")

    assert [str(finding) for finding in scan(tmp_path, ["layer"])] == [
        "layer/sub/deep.py:1: import subprocess"
    ]
