"""Importing the modules of the layers has no side effects (ADR-0007 rule 4).

`check_import_side_effects` imports every module of some packages in a new
interpreter whose HOME, XDG base directories and cwd are inside a sandbox directory.
The check fails when the imports change anything in the sandbox, change sys.path or
load a forbidden module. import-linter checks the import statements of the layers
only, so it misses a forbidden module that Python loads for them anyway, for
example through the parent package flex_cli.
"""

import json
import os
import subprocess
import sys
import textwrap
from collections.abc import Collection, Sequence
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
LAYERS_BELOW_UI = [
    "flex_cli.core",
    "flex_cli.commands",
    "flex_cli.plugins",
    "flex_cli.shell",
]
# The modules that the contracts in pyproject.toml forbid: the legacy packages and
# the removed libraries in the layers, the UI libraries below flex_cli.ui.
LEGACY = [
    "lcli",
    "flex_framework",
    "flex_ansible",
    "flex_cli.application",
    "flex_cli.etc",
    "flex_cli.handler",
]
REMOVED_LIBRARIES = ["fire", "blessings", "pinject"]
UI_LIBRARIES = ["click", "prompt_toolkit", "rich", "pyfiglet"]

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
# pkgutil.walk_packages. Then prints sys.path from before and after the imports, the
# names of the imported modules and the modules that the imports added to
# sys.modules, as JSON. What the modules print goes to stderr.
IMPORT_EVERY_MODULE = """\
import contextlib, importlib, json, pkgutil, sys

sys_path_before = list(sys.path)
sys_modules_before = set(sys.modules)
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
    "loaded": sorted(set(sys.modules) - sys_modules_before),
}
print(json.dumps(report))
"""


def check_import_side_effects(
    packages: Sequence[str],
    sandbox: Path,
    *,
    python_path: Sequence[Path] = (SRC,),
    forbidden: Collection[str] = (),
) -> list[str]:
    """Import every module of the packages in a new interpreter; return their names.

    The interpreter is `sys.executable`. Its cwd is `<sandbox>/work`, its HOME is
    `<sandbox>/home`, every XDG base directory is inside `sandbox`, and its environment
    holds nothing else but PYTHONPATH, which lists `python_path`, and
    PYTHONDONTWRITEBYTECODE.

    Fails the test when an import fails, when the imports create or remove anything
    below `sandbox` (the message names each path, relative to `sandbox`), when they
    change sys.path, or when they load a module named in `forbidden` or one of its
    submodules, also through a parent package (the message names each one).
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
    found = [f"  {name}" for name in sorted(forbidden) if _loaded(name, report)]
    if found:
        pytest.fail("\n".join([f"{importing} loaded forbidden modules:", *found]))
    modules: list[str] = report["modules"]
    return modules


def _loaded(name: str, report: dict[str, list[str]]) -> bool:
    """Whether the imports of the report loaded the module `name` or a submodule."""
    return any(
        module == name or module.startswith(f"{name}.") for module in report["loaded"]
    )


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


def test_importing_the_layers_loads_no_legacy_package_or_removed_library(
    tmp_path: Path,
) -> None:
    check_import_side_effects(LAYERS, tmp_path, forbidden=[*LEGACY, *REMOVED_LIBRARIES])


def test_importing_the_layers_below_ui_loads_no_ui_library(tmp_path: Path) -> None:
    # A separate interpreter: flex_cli.ui may load the UI libraries.
    check_import_side_effects(LAYERS_BELOW_UI, tmp_path, forbidden=UI_LIBRARIES)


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


def test_a_module_that_loads_a_forbidden_module_fails_the_check(
    packages: Path, sandbox: Path
) -> None:
    # Stubs named like a removed library and its submodule, and a module whose name
    # only starts like it.
    for stub in ["fire/__init__.py", "fire/core.py", "firewall.py"]:
        _write(packages / stub, "")
    _write(packages / "layer" / "__init__.py", "")
    _write(packages / "layer" / "cli.py", "import fire.core, firewall\n")

    with pytest.raises(pytest.fail.Exception) as failure:
        check_import_side_effects(
            ["layer"], sandbox, python_path=[packages], forbidden=["pinject", "fire"]
        )

    assert str(failure.value) == (
        "Importing the modules of layer loaded forbidden modules:\n  fire"
    )


@pytest.mark.parametrize("forbidden", ["legacy", "app.legacy"])
def test_a_forbidden_module_that_the_parent_package_loads_fails_the_check(
    packages: Path, sandbox: Path, forbidden: str
) -> None:
    # import-linter misses this case: app.layer imports nothing, but Python imports
    # its parent package app first.
    _write(packages / "legacy" / "__init__.py", "")
    _write(packages / "app" / "legacy" / "__init__.py", "")
    _write(packages / "app" / "__init__.py", f"import {forbidden}\n")
    _write(packages / "app" / "layer" / "__init__.py", "")

    with pytest.raises(pytest.fail.Exception) as failure:
        check_import_side_effects(
            ["app.layer"], sandbox, python_path=[packages], forbidden=[forbidden]
        )

    assert str(failure.value) == (
        f"Importing the modules of app.layer loaded forbidden modules:\n  {forbidden}"
    )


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
