import sys

import yaml


def _configure_yaml_loader() -> None:
    if sys.version_info[:2] == (3, 15) and sys.version_info.releaselevel != "final":
        # PyYAML's C loader segfaults on CPython 3.15 prereleases.
        setattr(yaml, "CSafeLoader", yaml.SafeLoader)


_configure_yaml_loader()
