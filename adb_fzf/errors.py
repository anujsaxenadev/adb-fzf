"""Error types for adb-fzf.

Each error maps to a process exit code and can carry an optional hint.
"""


class AdbFzfError(Exception):
    """Base class for expected, user-facing errors."""

    exit_code = 1

    def __init__(self, message, hint=None):
        super().__init__(message)
        self.message = message
        self.hint = hint

    def format(self):
        text = "adb-fzf: error: {}".format(self.message)
        if self.hint:
            text += "\n  hint: {}".format(self.hint)
        return text


class MissingBinaryError(AdbFzfError):
    """A required external binary (adb, fzf, clipboard tool) is missing."""

    exit_code = 127


class AdbError(AdbFzfError):
    """An adb command failed or a device is not usable."""

    exit_code = 1


class SelectionError(AdbFzfError):
    """A value must be chosen but interactive selection is not possible."""

    exit_code = 1


class SelectionCancelled(AdbFzfError):
    """The user cancelled the picker."""

    exit_code = 130

    def __init__(self):
        super().__init__("Selection cancelled.")


class UsageError(AdbFzfError):
    """The user passed invalid arguments."""

    exit_code = 2
