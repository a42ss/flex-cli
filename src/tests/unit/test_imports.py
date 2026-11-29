import importlib
import importlib.util
import pkgutil
from collections.abc import Iterator


def _package_modules(package_name: str) -> Iterator[str]:
    package = importlib.import_module(package_name)
    yield package_name
    package_path = getattr(package, "__path__", None)
    if package_path is not None:
        yield from (
            module.name
            for module in pkgutil.walk_packages(package_path, package.__name__ + ".")
        )


def test_all_package_modules_import() -> None:
    package_names = ["lcli", "flex_cli", "flex_framework"]
    if importlib.util.find_spec("ansible") is not None:
        package_names.append("flex_ansible")

    for package_name in package_names:
        for module_name in _package_modules(package_name):
            importlib.import_module(module_name)
