"""Importing the modules of the layers has no side effects (ADR-0007 rule 4).

`check_import_side_effects` imports every module of some packages in a new
interpreter whose HOME, XDG base directories and cwd are inside a sandbox directory.
The check fails when the imports change anything in the sandbox or change sys.path.
"""

import json
import os
import subprocess
import sys
import textwrap
from collections.abc import Sequence
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

SRC = Path(__file__).parents[3]
LAYERS = [
    "flex_cli.core",
    "flex_cli.commands",
    "flex_cli.plugins",
    "flex_cli.shell",
    "flex_cli.ui",
]

# HOME, the XDG base directories and the cwd of the interpreter, relative to the
# sandbox: the layout of the isolated_home fixture.
HOME = "home"
CWD = "work"
XDG_DIRECTORIES = {
    "XDG_CONFIG_HOME": "home/.config",
    "XDG_CACHE_HOME": "home/.cache",
    "XDG_DATA_HOME": "home/.local/share",
    "XDG_STATE_HOME": "home/.local/state",
    "XDG_RUNTIME_DIR": "runtime",
    "XDG_CONFIG_DIRS": "etc/xdg",
    "XDG_DATA_DIRS": "usr/share",
}

# Imports the packages named by the arguments and every module below them, found with
# pkgutil.walk_packages. Then prints sys.path from before and after the imports and the
# names of the imported modules, as JSON. What the modules print goes to stderr.
IMPORT_EVERY_MODULE = """\
import contextlib, importlib, json, pkgutil, sys

sys_path_before = list(sys.path)
modules = []
with contextlib.redirect_stdout(sys.stderr):
    for name in sys.argv[1:]:
        package = importlib.import_module(name)
        modules.append(name)
        for module in pkgutil.walk_packages(package.__path__, name + "."):
            importlib.import_module(module.name)
            modules.append(module.name)
report = {
    "sys.path before": sys_path_before,
    "sys.path after": sys.path,
    "modules": modules,
}
print(json.dumps(report))
"""


def check_import_side_effects(
    packages: Sequence[str], sandbox: Path, *, python_path: Sequence[Path] = (SRC,)
) -> list[str]:
    """Import every module of the packages in a new interpreter; return their names.

    The interpreter is `sys.executable`. Its cwd is `<sandbox>/work`, its HOME is
    `<sandbox>/home`, every XDG base directory is inside `sandbox`, and its environment
    holds nothing else but PYTHONPATH, which lists `python_path`, and
    PYTHONDONTWRITEBYTECODE.

    Fails the test when an import fails, when the imports create or remove anything
    below `sandbox` (the message names each path, relative to `sandbox`), or when
    they change sys.path.
    """
    home = sandbox / HOME
    cwd = sandbox / CWD
    home.mkdir(parents=True, exist_ok=True)
    cwd.mkdir(exist_ok=True)
    environment = {
        "HOME": str(home),
        **{name: str(sandbox / path) for name, path in XDG_DIRECTORIES.items()},
        "PYTHONPATH": os.pathsep.join(str(path) for path in python_path),
        # The import system would cache bytecode next to the imported sources.
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    before = _tree(sandbox)

    result = subprocess.run(  # noqa: S603 -- The current interpreter runs a fixed script.
        [sys.executable, "-c", IMPORT_EVERY_MODULE, *packages],
        cwd=cwd,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )

    importing = f"Importing the modules of {', '.join(packages)}"
    if result.returncode != 0:
        pytest.fail(
            f"{importing} failed with exit code {result.returncode}:\n{result.stderr}"
        )
    after = _tree(sandbox)
    changes = [f"  created {path}" for path in sorted(after - before)]
    changes += [f"  removed {path}" for path in sorted(before - after)]
    if changes:
        pytest.fail(
            "\n".join([f"{importing} changed the contents of {sandbox}:", *changes])
        )
    report = json.loads(result.stdout)
    if report["sys.path after"] != report["sys.path before"]:
        pytest.fail(
            f"{importing} changed sys.path:\n"
            f"  before: {report['sys.path before']}\n"
            f"  after:  {report['sys.path after']}"
        )
    modules: list[str] = report["modules"]
    return modules


def _tree(directory: Path) -> set[str]:
    """The paths of everything below `directory`, relative to it."""
    return {path.relative_to(directory).as_posix() for path in directory.rglob("*")}


def _module_names(src: Path, packages: Sequence[str]) -> list[str]:
    """The names of the modules of the packages, from their .py files below `src`."""
    names = []
    for package in packages:
        for path in src.joinpath(*package.split(".")).rglob("*.py"):
            parts = path.relative_to(src).with_suffix("").parts
            names.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return sorted(names)


def _write(path: Path, code: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(code), encoding="utf-8")


def test_importing_the_layers_creates_nothing_and_keeps_sys_path(
    tmp_path: Path,
) -> None:
    modules = check_import_side_effects(LAYERS, tmp_path)

    assert sorted(modules) == _module_names(SRC, LAYERS)


# The check, applied to temporary packages


@pytest.fixture
def packages(isolated_home: Path, tmp_path: Path) -> Path:
    """The directory of the temporary packages, on the PYTHONPATH of the imports.

    isolated_home moves the HOME, XDG directories and cwd of the test into tmp_path,
    so that the temporary packages can't write anywhere else, even if the check
    didn't isolate the imports.
    """
    return tmp_path / "packages"


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    return tmp_path / "sandbox"


def test_the_check_imports_every_module_of_the_packages(
    packages: Path, sandbox: Path
) -> None:
    for file in ["one/__init__.py", "one/a.py", "one/sub/__init__.py", "one/sub/b.py"]:
        _write(packages / file, "")
    _write(packages / "two" / "__init__.py", "")

    modules = check_import_side_effects(["one", "two"], sandbox, python_path=[packages])

    assert modules == ["one", "one.a", "one.sub", "one.sub.b", "two"]


def test_a_module_that_creates_a_directory_on_import_fails_the_check(
    packages: Path, sandbox: Path
) -> None:
    _write(packages / "side_effects" / "__init__.py", "")
    _write(
        packages / "side_effects" / "cache.py",
        """\
        import os
        from pathlib import Path

        Path(os.environ["XDG_CACHE_HOME"], "side-effects").mkdir(parents=True)
        """,
    )

    with pytest.raises(pytest.fail.Exception) as failure:
        check_import_side_effects(["side_effects"], sandbox, python_path=[packages])

    assert str(failure.value) == (
        f"Importing the modules of side_effects changed the contents of {sandbox}:\n"
        "  created home/.cache\n"
        "  created home/.cache/side-effects"
    )


def test_home_every_xdg_directory_and_the_cwd_are_in_the_sandbox(
    packages: Path, sandbox: Path
) -> None:
    variables = ["HOME", *XDG_DIRECTORIES]
    _write(
        packages / "everywhere" / "__init__.py",
        f"""\
        import os
        from pathlib import Path

        Path("created-on-import").mkdir()
        for variable in {variables!r}:
            Path(os.environ[variable], "created-on-import").mkdir(parents=True)
        """,
    )

    with pytest.raises(pytest.fail.Exception) as failure:
        check_import_side_effects(["everywhere"], sandbox, python_path=[packages])

    named = set(str(failure.value).splitlines())
    for directory in [CWD, HOME, *XDG_DIRECTORIES.values()]:
        assert f"  created {directory}/created-on-import" in named


def test_a_module_that_removes_a_directory_on_import_fails_the_check(
    packages: Path, sandbox: Path
) -> None:
    _write(
        packages / "remover" / "__init__.py",
        """\
        import os

        os.rmdir(os.environ["HOME"])
        """,
    )

    with pytest.raises(pytest.fail.Exception) as failure:
        check_import_side_effects(["remover"], sandbox, python_path=[packages])

    assert str(failure.value) == (
        f"Importing the modules of remover changed the contents of {sandbox}:\n"
        "  removed home"
    )


def test_a_module_that_changes_sys_path_on_import_fails_the_check(
    packages: Path, sandbox: Path
) -> None:
    _write(
        packages / "path_changer" / "__init__.py",
        """\
        import sys

        sys.path.append("added-on-import")
        """,
    )

    with pytest.raises(pytest.fail.Exception) as failure:
        check_import_side_effects(["path_changer"], sandbox, python_path=[packages])

    heading, before, after = str(failure.value).splitlines()
    assert heading == "Importing the modules of path_changer changed sys.path:"
    assert "added-on-import" not in before
    assert after.endswith(", 'added-on-import']")


def test_a_module_that_fails_to_import_fails_the_check(
    packages: Path, sandbox: Path
) -> None:
    _write(packages / "broken" / "__init__.py", "raise RuntimeError('on import')\n")

    with pytest.raises(pytest.fail.Exception) as failure:
        check_import_side_effects(["broken"], sandbox, python_path=[packages])

    message = str(failure.value)
    assert message.startswith(
        "Importing the modules of broken failed with exit code 1:\n"
    )
    assert message.endswith("RuntimeError: on import\n")
