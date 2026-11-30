"""Rules for the code of the five layers, checked with a scanner.

- Only core/process.py may start processes (ADR-0006).
- Modules import the other modules of flex_cli relatively (`from .paths import
  ensure_dir`). mypy names the files below src/ `src.flex_cli...`, so it types the
  names of an absolute import of flex_cli as Any, out of reach of its strict checks.
"""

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
ABSOLUTE_IMPORT = "absolute import of flex_cli"


class Finding(NamedTuple):
    path: Path
    line: int
    rule: str

    def __str__(self) -> str:
        return f"{self.path.as_posix()}:{self.line}: {self.rule}"


def scan(root: Path, directories: Sequence[str]) -> list[Finding]:
    """Find code that breaks a rule in the Python files below `root / directory`.

    Reports `import subprocess` (any import of the module), `os.system`, `os.popen`,
    `shell=True` and absolute imports of flex_cli, sorted, with paths relative to
    `root`.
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
                package = alias.name.partition(".")[0]
                if package == "subprocess":
                    yield node.lineno, "import subprocess"
                elif package == "flex_cli":
                    yield node.lineno, ABSOLUTE_IMPORT
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            package = node.module.partition(".")[0]
            if package == "subprocess":
                yield node.lineno, "import subprocess"
            elif package == "flex_cli":
                yield node.lineno, ABSOLUTE_IMPORT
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

    assert [
        str(f)
        for f in findings
        if f.rule != ABSOLUTE_IMPORT and (f.path, f.rule) not in ALLOWED
    ] == []


def test_the_scan_of_the_layers_finds_the_process_runner() -> None:
    findings = scan(FLEX_CLI, LAYERS)

    assert {(f.path, f.rule) for f in findings if f.rule != ABSOLUTE_IMPORT} == ALLOWED


def test_the_layers_import_flex_cli_relatively() -> None:
    findings = scan(FLEX_CLI, LAYERS)

    assert [str(f) for f in findings if f.rule == ABSOLUTE_IMPORT] == []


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
        import flex_cli.core.paths
        from flex_cli.core.process import run_shell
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
        "layer/starts.py:10: absolute import of flex_cli",
        "layer/starts.py:11: absolute import of flex_cli",
    ]


@pytest.mark.parametrize(
    "statement",
    [
        "import flex_cli",
        "import flex_cli.core.errors as errors",
        "import os, flex_cli.core",
        "from flex_cli import core",
        "from flex_cli.core.errors import UsageError",
    ],
)
def test_scan_reports_an_absolute_import_of_flex_cli(
    tmp_path: Path, statement: str
) -> None:
    _write(tmp_path / "layer" / "imports.py", f"{statement}\n")

    assert [str(finding) for finding in scan(tmp_path, ["layer"])] == [
        "layer/imports.py:1: absolute import of flex_cli"
    ]


def test_scan_accepts_relative_imports_and_other_packages(tmp_path: Path) -> None:
    _write(
        tmp_path / "layer" / "imports.py",
        """\
        from . import errors
        from .errors import UsageError
        from ..core.paths import ensure_dir
        import flex_cli_plugin
        from flex_clipboard import copy
        """,
    )

    assert scan(tmp_path, ["layer"]) == []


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
