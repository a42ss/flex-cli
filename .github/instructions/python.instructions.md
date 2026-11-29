---
applyTo: "src/**/*.py,tools/**/*.py,bin/**/*.py"
---

# Python code

- Code must run on every Python version in the CI matrix
  (`.github/workflows/python-package.yml`). Don't use syntax newer than the declared minimum.
- Format with `make format` (Black at 88 columns and isort with `--profile=black` default spacing).
- Type-hint every new or changed function and keep `mypy` clean.
- Never create a module `name.py` next to a package directory `name/`: the package silently
  shadows the module (this already happened, see `docs/reviews/2026-11-28-baseline-review.md`).
- No side effects at import or class-definition time: no filesystem, environment, `os.getcwd()`
  or network access in module or class bodies.
- Avoid global mutable state and mutable class-level defaults; pass dependencies explicitly.
- Subprocesses: pass argument lists. If a shell is unavoidable, quote every interpolated value
  with `shlex.quote`. Never use `os.system`. Always propagate exit codes to the caller.
- Use `pathlib`, `shutil` and `os` APIs for filesystem work, never shell commands such as
  `rm`, `ln` or `mkdir`.
- Raise specific exceptions (`FlexException` or `LcliException` subclasses) and never swallow
  exceptions silently. CLI entry points must exit non-zero on failure.
- Tests use pytest, one behavior per test. Isolate `HOME`, cwd, environment variables and
  `sys.argv` with `tmp_path` and `monkeypatch`. No network access. Reset singletons between tests
  (for example `monkeypatch.delattr(Input, "instance", raising=False)` for
  `flex_framework.console.input.Input`).
