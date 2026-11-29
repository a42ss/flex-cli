"""Contract tests of the integrations and the platform (ADR-0009, F-50 to F-52).

The Ansible tests run lcli with a stub of ansible on PYTHONPATH, which comes before
the packages of the virtual environment, or with ansible blocked by a
sitecustomize.py, so they don't depend on whether the ansible extra is installed.
F-51 and F-52 are checked where the project declares them: the Python versions in
pyproject.toml, and the smoke test of the Docker image in the Makefile, which no test
runs. The proxy tests of test_shell_session.py, which run with /bin/bash (bash 3.2 on
macOS) and with the bash on PATH, cover the bash versions of F-51.
"""

import json
import re
import shlex
import textwrap
import tomllib
from collections.abc import Mapping
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

import pytest

from .harness import Cli, Workspace
from .inventory import REPOSITORY

# The modules of ansible that flex_ansible imports, as in the stubs of
# src/tests/unit/test_lcli_command_registration.py. Playbook.load() reads the plays
# of a playbook with their vars; PlaybookCLI does nothing.
ANSIBLE_STUB = {
    "ansible/__init__.py": "",
    "ansible/cli/__init__.py": "",
    "ansible/cli/playbook.py": """
        class PlaybookCLI:
            def __init__(self, args):
                self.args = args

            def parse(self):
                pass

            def _play_prereqs(self):
                return None, None, None
        """,
    "ansible/playbook/__init__.py": """
        import yaml


        class Play:
            def __init__(self, data):
                self.vars = data.get("vars", {})


        class Playbook:
            def __init__(self, plays):
                self._plays = plays

            @staticmethod
            def load(file_name, variable_manager=None, loader=None):
                with open(file_name, encoding="utf-8") as playbook:
                    return Playbook([Play(play) for play in yaml.safe_load(playbook)])

            def get_plays(self):
                return self._plays
        """,
}
# A sitecustomize.py that blocks ansible, whether or not it's installed: importing it
# raises ModuleNotFoundError. It creates the file "blocked" next to itself when it runs.
NO_ANSIBLE = """
    import pathlib
    import sys

    sys.modules["ansible"] = None
    pathlib.Path(__file__).with_name("blocked").touch()
    """

# Two plays, which lcli exposes as the commands update_web_servers and
# update_db_servers.
PLAYBOOK = """
    - name: Update the web servers
      hosts: web
      tags: [web]
      vars:
        lcli:
          id: update_web_servers
          description: Update the web servers
      tasks: []
    - name: Update the database servers
      hosts: db
      tags: [db]
      vars:
        lcli:
          id: update_db_servers
          description: Update the database servers
      tasks: []
    """
INVENTORY = """
    web:
      hosts:
        web1:
    db:
      hosts:
        db1:
    """
# The wrapper "servers" exposes the plays of the playbook {playbook}, run with the
# inventory {inventory}, through the wrapper classes of flex_ansible.
ANSIBLE_CONFIG = """
    commands:
      servers:
        type: wrapper
        description: Configure the servers
        args:
          wrapper: ansible_wrapper
          command: ansible-playbook
          playbook: {playbook}
          inventory: {inventory}
    commands_wrappers:
      ansible_wrapper:
        handler: flex_ansible.command.wrapper.ansible.AnsibleWrapper
        builder: flex_ansible.command.wrapper.ansible.AnsibleWrapper._Builder
        args_config: null
    """
# A command file without Ansible.
DEPLOY_CONFIG = """
    commands:
      deploy:
        type: wrapper
        description: Deploy the application
        args:
          wrapper: base_wrapper
          command: deploy-tool
        commands:
          list_type: list
          release:
            type: cli
            description: Release the application
            args:
              command: deploy-tool release
    """


class AnsibleProject(NamedTuple):
    """The playbook and the inventory of the ansible_project fixture, and the
    variables that put the stub of ansible on PYTHONPATH."""

    playbook: str
    inventory: str
    env: dict[str, str]


def write_files(directory: Path, files: Mapping[str, str]) -> Path:
    """Write ``files``, relative paths mapped to text that is dedented after removing
    one leading newline, below ``directory``; return ``directory``."""
    for path, text in files.items():
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(text.removeprefix("\n")), encoding="utf-8")
    return directory


def lists(output: str, name: str, description: str) -> bool:
    """Whether the help ``output`` lists the command ``name`` with a description that
    starts with ``description``, after spaces or on the next line."""
    entry = rf"^\s*{re.escape(name)}\s+{re.escape(description)}\b"
    return re.search(entry, output, re.MULTILINE) is not None


def recipe(makefile: str, target: str) -> list[str]:
    """The command lines of the recipe of ``target`` in the text of a Makefile, as
    make passes them to the shell: without the prefixes @, - and +, and with $$
    unescaped. Variables such as $(IMAGE) stay as they are."""
    lines = makefile.splitlines()
    rule = re.compile(rf"{re.escape(target)}\s*:(?!=)")
    starts = [number for number, line in enumerate(lines) if rule.match(line)]
    assert starts, f"The Makefile has no rule for {target}."
    commands: list[str] = []
    for line in lines[starts[0] + 1 :]:
        if not line.startswith("\t"):
            break
        commands.append(line[1:].lstrip(" @-+").replace("$$", "$"))
    return commands


def and_list(script: str) -> list[list[str]]:
    """The words of each command of ``script``, a shell script that joins its commands
    with &&. Other operators, such as || or ;, stay among the words of a command."""
    lexer = shlex.shlex(script, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    commands: list[list[str]] = [[]]
    for word in lexer:
        if word == "&&":
            commands.append([])
        else:
            commands[-1].append(word)
    return commands


@pytest.fixture
def ansible_project(workspace: Workspace) -> AnsibleProject:
    """The workspace with ANSIBLE_CONFIG, its playbook and inventory in work/ansible/,
    a fake ansible-playbook, and the stub of ansible in stubs/."""
    stubs = write_files(workspace.root / "stubs", ANSIBLE_STUB)
    playbook = workspace.project_file("ansible/site.yml", PLAYBOOK)
    inventory = workspace.project_file("ansible/hosts.yml", INVENTORY)
    workspace.project_config(
        "commands.yml",
        ANSIBLE_CONFIG.format(
            playbook=json.dumps(str(playbook)), inventory=json.dumps(str(inventory))
        ),
    )
    workspace.fake_executable("ansible-playbook")
    return AnsibleProject(str(playbook), str(inventory), {"PYTHONPATH": str(stubs)})


@pytest.mark.integration
@pytest.mark.feature("F-50")
def test_the_ansible_wrapper_lists_the_plays_of_the_playbook(
    ansible_project: AnsibleProject, workspace: Workspace, cli: Cli
) -> None:
    result = cli("lcli", "servers", env=ansible_project.env)

    assert result.returncode == 0, result.output
    assert lists(result.output, "update_web_servers", "Update the web servers")
    assert lists(result.output, "update_db_servers", "Update the database servers")
    assert workspace.calls() == []


@pytest.mark.integration
@pytest.mark.feature("F-50")
def test_a_play_runs_ansible_playbook_with_the_playbook_and_the_inventory(
    ansible_project: AnsibleProject, workspace: Workspace, cli: Cli
) -> None:
    result = cli("lcli", "servers", "update_db_servers", env=ansible_project.env)

    assert result.returncode == 0, result.output
    playbook, inventory = ansible_project.playbook, ansible_project.inventory
    # Changes with C-21: the command will pass the play's own tags (db) instead of
    # these hard-coded ones.
    tags = "--tags=security,performance,db_servers"
    assert [(call["name"], call["argv"]) for call in workspace.calls()] == [
        ("ansible-playbook", [playbook, "-i", inventory, tags])
    ]


@pytest.mark.integration
@pytest.mark.feature("F-50")
def test_without_ansible_the_help_still_lists_the_commands(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.project_config("commands.yml", DEPLOY_CONFIG)
    blocker = write_files(
        workspace.root / "no-ansible", {"sitecustomize.py": NO_ANSIBLE}
    )

    result = cli("lcli", "--", "--help", env={"PYTHONPATH": str(blocker)})

    assert (blocker / "blocked").exists(), "lcli didn't run the sitecustomize.py"
    assert result.returncode == 0, result.output
    assert lists(result.output, "deploy", "Deploy the application")


@pytest.mark.unit
@pytest.mark.feature("F-51")
def test_the_package_requires_python_3_11_or_newer() -> None:
    pyproject = tomllib.loads((REPOSITORY / "pyproject.toml").read_text("utf-8"))

    assert pyproject["project"]["requires-python"] == ">=3.11,<4"


@pytest.mark.unit
@pytest.mark.feature("F-52")
def test_the_docker_smoke_test_runs_the_programs_without_network_access() -> None:
    [command] = recipe((REPOSITORY / "Makefile").read_text("utf-8"), "docker-test")
    *docker, script = shlex.split(command)

    # A container of $(IMAGE), without a network, runs the script.
    assert docker[:2] == ["docker", "run"]
    assert ("--network", "none") in list(pairwise(docker))
    assert "$(IMAGE)" in docker
    # The script succeeds only if each of these commands succeeds.
    commands = and_list(script)
    assert ["flex-cli", "--version"] in commands
    assert ["lcli", "--", "--help"] in commands
    assert ["fcli", "--", "--help"] in commands
