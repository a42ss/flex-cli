import os
import sys
from typing import Optional

from . import EXECUTABLE_NAME


def main(init_params: Optional[dict] = None) -> int:
    cwd = process_working_directory()
    if init_params is None:
        init_params = {}
    try:
        from lcli.app import App
        from lcli.command.exceptions import CommandFailedError

        project_root_path = os.path.realpath(os.path.dirname(__file__))
        app = App(
            app_path=project_root_path,
            executable_name=EXECUTABLE_NAME,
            init_params=init_params,
            cwd=cwd,
        )
        app.logger.info("start")
        try:
            app.run()
        except CommandFailedError as error:
            return error.returncode
        app.logger.info("end")
        return 0
    except ModuleNotFoundError as error:
        print("Module dependencies are not met: " + str(error), file=sys.stderr)
        print("Missing module: " + str(error.name), file=sys.stderr)
        if error.name == "ansible" or (
            error.name and error.name.startswith("ansible.")
        ):
            print(
                'Install the optional dependency with: pip install "flex-cli[ansible]"',
                file=sys.stderr,
            )
        else:
            print(
                "Please install all requirements defined in requirements.txt of "
                + EXECUTABLE_NAME
                + " before running the application.",
                file=sys.stderr,
            )
        return 1

    except KeyboardInterrupt:
        print("Execution stopped by keyboard interrupt signal.", file=sys.stderr)
        return 130
    except Exception as error:
        print("Unexpected error: " + str(error), file=sys.stderr)
        return 1


def process_working_directory():
    cwd = os.getcwd()

    found_cwd = False
    to_remove_args = []

    for param in sys.argv:
        if found_cwd:
            to_remove_args.append(param)
            cwd = param
            break
        if param == "--cwd":
            to_remove_args.append(param)
            found_cwd = True

    for flag in to_remove_args:
        sys.argv.remove(flag)

    sys.path.append(cwd)
    return cwd


if __name__ == "__main__":
    sys.exit(main({}))
