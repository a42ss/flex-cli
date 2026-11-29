import os
import subprocess  # nosec B404 # Git is invoked through reviewed argument lists.

from lcli.app import App
from lcli.tools import BaseTool


def _execute(arguments: list[str]) -> int:
    return subprocess.call(  # noqa: S603, S607 -- Git argv keeps values separate.  # nosec B603 # User values remain individual Git arguments.
        arguments
    )


def _execute_output(arguments: list[str]) -> tuple[bytes, int]:
    process = subprocess.Popen(  # noqa: S603, S607 -- Git argv keeps values separate.  # nosec B603 # User values remain individual Git arguments.
        arguments, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    output, _ = process.communicate()
    return output, process.wait()


class Git(BaseTool):
    """Git vcs interaction"""

    _command_name = "git"

    def __init__(self, app: App) -> None:
        super().__init__(app)
        self._command_variables = self._app.get_config_object().get(
            ["commands_defaults", self._command_name], default={}
        )

    def pull(self) -> None:
        """Fetch changes from repo"""
        _execute(["git", "pull", "origin", self.branch()])

    def fetch(self) -> None:
        """Fetch changes from repo"""
        _execute(["git", "fetch", "origin"])

    def commit(self, message: str = "") -> None:
        """Commit changes with message or ask for it"""
        arguments = ["git", "commit"]
        if message:
            arguments.extend(["-m", message])
        _execute(arguments)

    def add(self) -> None:
        """Add all changes to commit"""
        _execute(["git", "add", "."])

    def status(self) -> None:
        """Show changed files"""
        _execute(["git", "status"])

    def diff(self) -> None:
        """Show changes"""
        _execute(["git", "diff"])

    def save(self, message: str = "") -> None:
        """Auto commit and push all changes"""
        self.add()
        if message != "":
            self.commit(message)
        else:
            self.commit(
                self.branch() + " " + self._command_variables.get("autocommit_message")
            )
        self.push()

    def amend(self) -> None:
        """Amend current changes"""
        self.add()
        _execute(["git", "commit", "--amend", "--reset-author"])

    def cp(self, message: str = "") -> None:
        """Auto commit and push all changes"""
        self.add()
        self.commit(message)
        self.push()

    def push(self, force: bool = False, remote: str = "") -> None:
        """Push changes to remote repo"""
        arguments = ["git", "push", "origin", self.branch()]
        if force:
            arguments.append("-f")
        _execute(arguments)

    def branch(self) -> str:
        """Push changes to remote repo"""
        output, returncode = _execute_output(["git", "branch"])
        if returncode == 0:
            for line in output.decode().splitlines():
                if line.startswith("* "):
                    return line[2:].strip()
        return ""

    def pwd(self) -> str:
        return os.getcwd()

    def cli_info(self) -> list[str]:
        """Provide cli headline information"""
        return [self.pwd(), self.branch()]
