from lcli.config import CommandParam


class CommandException(Exception):
    pass


class CommandFailedError(CommandException):
    def __init__(self, returncode: int):
        self.returncode = returncode
        super().__init__("Command failed with exit code " + str(returncode))


class RequiredParameterException(CommandException):
    def __init__(self, parameter: CommandParam):
        self.parameter = parameter
