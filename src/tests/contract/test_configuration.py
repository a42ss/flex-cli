"""Contract tests of the configuration: layers, command files, merging, validation, the
cache and Python modules next to the configuration (ADR-0009, F-01 to F-06).

The tests use the legacy locations ~/.config/.lcli/ and ./.lcli/. They stay readable
after C-01, with a deprecation warning on stderr, so the tests don't expect stderr to
be empty.
"""

import re
from pathlib import Path

import pytest

from .harness import Cli, Workspace

pytestmark = pytest.mark.integration

# A line of the help that lists "helper", a group of the package defaults.
HELPER = re.compile(r"^\s*helper\b", re.MULTILINE)

# The type of the command "deploy" is invalid, on line 3 of the file.
INVALID_TYPE = """
    commands:
      deploy:
        type: shell
        description: Deploy the application
    """

# A function command "greet" that calls greet() of the module {module}.
GREET_COMMAND = """
    commands:
      greet:
        type: function
        description: Greet the user
        args:
          command: {module}.greet
    """

# A module whose greet() returns a greeting that names the module.
GREET_MODULE = '''
    def greet():
        """Greet the user."""
        return "Hello from " + __name__
    '''

# Modules of function commands: in the project configuration directory and in the cwd.
PROJECT_MODULES = [
    pytest.param(".lcli/localtool.py", id="project-configuration-directory"),
    pytest.param("cwdtool.py", id="cwd"),
]


def deploy_wrapper(command: str, description: str = "Deploy the application") -> str:
    """Return a command file that defines the wrapper "deploy", described by
    ``description``, whose command "release" runs ``command``."""
    return f"""
        commands:
          deploy:
            type: wrapper
            description: {description}
            args:
              wrapper: base_wrapper
              command: deploy-tool
            commands:
              list_type: list
              release:
                type: cli
                description: Release the application
                args:
                  command: {command}
        """


def runs(workspace: Workspace) -> list[tuple[str, list[str]]]:
    """Return the name and the arguments of each run of a fake executable."""
    return [(call["name"], call["argv"]) for call in workspace.calls()]


@pytest.mark.feature("F-01")
def test_the_help_shows_the_project_layer_over_the_user_layer(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.user_config(
        "commands.yml",
        deploy_wrapper("user-deploy release", "Deploy with the user's tool"),
    )
    workspace.project_config(
        "commands.yml",
        deploy_wrapper("project-deploy release", "Deploy with the project's tool"),
    )

    result = cli("lcli")

    assert result.returncode == 0, result.output
    assert "Deploy with the project's tool" in result.output
    assert "Deploy with the user's tool" not in result.output
    assert HELPER.search(result.output), result.output


@pytest.mark.feature("F-01")
def test_a_command_redefined_in_the_project_layer_runs_the_project_tool(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.user_config("commands.yml", deploy_wrapper("user-deploy release"))
    workspace.project_config("commands.yml", deploy_wrapper("project-deploy release"))
    workspace.fake_executable("user-deploy")
    workspace.fake_executable("project-deploy")

    result = cli("lcli", "deploy", "release")

    assert result.returncode == 0, result.output
    assert runs(workspace) == [("project-deploy", ["release"])]


@pytest.mark.feature("F-02")
def test_a_command_runs_from_its_command_file_and_commands_yml_overrides_it(
    workspace: Workspace, cli: Cli
) -> None:
    # Only commands/deploy.yml names the wrapper of "deploy", so "release" runs only
    # when both files are read; commands.yml replaces its command.
    workspace.project_config(
        "commands/deploy.yml", deploy_wrapper("deploy-tool release")
    )
    workspace.project_config(
        "commands.yml",
        """
        commands:
          deploy:
            type: wrapper
            commands:
              list_type: list
              release:
                type: cli
                args:
                  command: deploy-tool release --from commands.yml
        """,
    )
    workspace.fake_executable("deploy-tool")

    result = cli("lcli", "deploy", "release")

    assert result.returncode == 0, result.output
    assert runs(workspace) == [("deploy-tool", ["release", "--from", "commands.yml"])]


@pytest.mark.feature("F-02")
@pytest.mark.xfail(
    strict=True,
    reason="C-02: every *.yaml and *.yml file under commands/ is read on every run",
)
@pytest.mark.parametrize(
    "path",
    [
        pytest.param("commands/other.yml", id="differently-named-file"),
        pytest.param("commands/sub/deploy.yml", id="subdirectory"),
        pytest.param("commands/deploy.yaml", id="yaml-extension"),
    ],
)
def test_every_command_file_is_read(workspace: Workspace, cli: Cli, path: str) -> None:
    workspace.project_config(path, deploy_wrapper("deploy-tool release"))
    workspace.fake_executable("deploy-tool")

    result = cli("lcli", "deploy", "release")

    assert result.returncode == 0, result.output
    assert runs(workspace) == [("deploy-tool", ["release"])]


@pytest.mark.feature("F-03")
def test_a_project_file_adds_a_command_to_a_wrapper_of_the_user_layer(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.user_config("commands.yml", deploy_wrapper("deploy-tool release"))
    workspace.project_config(
        "commands.yml",
        """
        commands:
          deploy:
            type: wrapper
            commands:
              list_type: list
              rollback:
                type: cli
                description: Roll back the last release
                args:
                  command: deploy-tool rollback
        """,
    )

    result = cli("lcli", "deploy")

    assert result.returncode == 0, result.output
    assert "Release the application" in result.output
    assert "Roll back the last release" in result.output


@pytest.mark.feature("F-03")
def test_available_groups_of_the_project_replace_the_list_of_the_user(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.user_config(
        "commands.yml",
        """
        available_groups: [ops]
        commands:
          ops:
            type: group
            description: Operations commands
            commands:
              list_type: list
              servers:
                type: wrapper
                description: Manage the servers
                args: {wrapper: base_wrapper, command: servers}
          dev:
            type: group
            description: Development commands
            commands:
              list_type: list
              tests:
                type: wrapper
                description: Run the tests
                args: {wrapper: base_wrapper, command: tests}
        """,
    )
    workspace.project_config("commands.yml", "available_groups: [dev]\n")

    result = cli("lcli")

    assert result.returncode == 0, result.output
    assert "Development commands" in result.output
    assert "Operations commands" not in result.output


@pytest.mark.feature("F-04")
def test_an_invalid_file_is_reported_with_the_key_path_and_the_file(
    workspace: Workspace, cli: Cli
) -> None:
    path = workspace.project_config("commands.yml", INVALID_TYPE)

    result = cli("lcli", "deploy")

    assert result.returncode == 1, result.output  # Changes with C-03: exits 2.
    assert "Configuration error" in result.output
    assert "commands/deploy/type" in result.output
    assert str(path) in result.output


@pytest.mark.feature("F-04")
@pytest.mark.xfail(strict=True, reason="C-03: configuration errors exit 2")
def test_an_invalid_file_exits_2(workspace: Workspace, cli: Cli) -> None:
    workspace.project_config("commands.yml", INVALID_TYPE)

    result = cli("lcli", "deploy")

    assert result.returncode == 2, result.output


@pytest.mark.feature("F-04")
@pytest.mark.xfail(
    strict=True, reason="C-03: configuration errors name the file and the line"
)
def test_a_configuration_error_names_the_file_and_the_line(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.project_config("commands.yml", INVALID_TYPE)

    result = cli("lcli", "deploy")

    assert ".lcli/commands.yml:3" in result.output


@pytest.mark.feature("F-04")
@pytest.mark.xfail(
    strict=True,
    reason="C-03: a wrapper without args.wrapper is a validation error (R-27)",
)
def test_a_wrapper_without_args_wrapper_is_a_validation_error(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.project_config(
        "commands.yml",
        """
        commands:
          deploy:
            type: wrapper
            description: Deploy the application
            args:
              command: deploy-tool
            commands:
              list_type: list
              release:
                type: cli
                description: Release the application
                args:
                  command: deploy-tool release
        """,
    )
    workspace.fake_executable("deploy-tool")

    result = cli("lcli", "deploy", "release")

    assert result.returncode == 2, result.output
    assert ".lcli/commands.yml" in result.output
    assert runs(workspace) == []


@pytest.mark.feature("F-05")
def test_the_debug_flag_bypasses_the_cache(workspace: Workspace, cli: Cli) -> None:
    workspace.project_config("commands.yml", deploy_wrapper("deploy-tool release"))
    workspace.fake_executable("deploy-tool")
    assert cli("lcli", "deploy", "release").returncode == 0
    workspace.project_config(
        "commands.yml", deploy_wrapper("deploy-tool release --edited")
    )

    result = cli("lcli", "-d", "deploy", "release")

    assert result.returncode == 0, result.output
    assert runs(workspace)[-1] == ("deploy-tool", ["release", "--edited"])


@pytest.mark.feature("F-05")
def test_an_edit_takes_effect_after_cache_clear(workspace: Workspace, cli: Cli) -> None:
    workspace.project_config("commands.yml", deploy_wrapper("deploy-tool release"))
    workspace.fake_executable("deploy-tool")
    assert cli("lcli", "deploy", "release").returncode == 0
    workspace.project_config(
        "commands.yml", deploy_wrapper("deploy-tool release --edited")
    )

    before = cli("lcli", "deploy", "release")
    cleared = cli("lcli", "helper", "cache_clear")
    after = cli("lcli", "deploy", "release")

    assert before.returncode == 0, before.output
    assert cleared.returncode == 0, cleared.output
    assert after.returncode == 0, after.output
    assert runs(workspace) == [
        ("deploy-tool", ["release"]),
        ("deploy-tool", ["release"]),  # Changes with C-04: the cache hides the edit.
        ("deploy-tool", ["release", "--edited"]),
    ]


@pytest.mark.feature("F-05")
@pytest.mark.xfail(
    strict=True, reason="C-04: the cache is invalidated when a source file changes"
)
def test_an_edit_takes_effect_at_once(workspace: Workspace, cli: Cli) -> None:
    workspace.project_config("commands.yml", deploy_wrapper("deploy-tool release"))
    workspace.fake_executable("deploy-tool")
    assert cli("lcli", "deploy", "release").returncode == 0
    # The edit changes the size of the file, which a cache that checks sizes and
    # modification times detects even within the resolution of the clock.
    workspace.project_config(
        "commands.yml", deploy_wrapper("deploy-tool release --edited")
    )

    result = cli("lcli", "deploy", "release")

    assert result.returncode == 0, result.output
    assert runs(workspace)[-1] == ("deploy-tool", ["release", "--edited"])


@pytest.mark.feature("F-06")
@pytest.mark.parametrize("module", PROJECT_MODULES)
def test_a_function_command_imports_a_module_of_the_project(
    workspace: Workspace, cli: Cli, module: str
) -> None:
    name = Path(module).stem
    workspace.project_file(module, GREET_MODULE)
    workspace.project_config("commands.yml", GREET_COMMAND.format(module=name))

    result = cli("lcli", "greet")

    # Changes with C-05: the directory of the module must be trusted first.
    assert result.returncode == 0, result.output
    assert result.stdout == f"Hello from {name}\n"


@pytest.mark.feature("F-06")
@pytest.mark.xfail(
    strict=True, reason="C-05: Python code is imported only from trusted directories"
)
@pytest.mark.parametrize("module", PROJECT_MODULES)
def test_a_function_command_needs_the_directory_of_its_module_to_be_trusted(
    workspace: Workspace, cli: Cli, module: str
) -> None:
    name = Path(module).stem
    workspace.project_file(module, GREET_MODULE)
    workspace.project_config("commands.yml", GREET_COMMAND.format(module=name))

    untrusted = cli("lcli", "greet")

    assert untrusted.returncode == 2, untrusted.output
    assert "flex-cli trust" in untrusted.stderr

    trust = cli("flex-cli", "trust", workspace.work / Path(module).parent)
    trusted = cli("lcli", "greet")

    assert trust.returncode == 0, trust.output
    assert trusted.returncode == 0, trusted.output
    assert trusted.stdout == f"Hello from {name}\n"
