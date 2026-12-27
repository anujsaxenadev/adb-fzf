"""Video player adapter for screen mirroring."""

import os
import shlex
import shutil

from ..errors import MissingBinaryError, UsageError

DEFAULT_FFPLAY_ARGS = (
    "-framerate", "120",
    "-probesize", "64",
    "-loglevel", "panic",
    "-sync", "video",
    "-",
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUNDLED_FFPLAY = os.path.join(REPO_ROOT, "ffplay")


def _is_executable(path):
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


class VideoPlayer:
    """Build the player command and find the ffplay binary."""

    def __init__(self, which=shutil.which, bundled_path=BUNDLED_FFPLAY,
                 executable_check=_is_executable):
        self._which = which
        self._bundled_path = bundled_path
        self._executable_check = executable_check

    def bundled(self):
        if self._bundled_path and self._executable_check(self._bundled_path):
            return self._bundled_path
        return None

    def default_command(self):
        executable = self._which("ffplay") or self.bundled()
        if not executable:
            raise MissingBinaryError(
                "ffplay not found.",
                hint=(
                    "Install ffmpeg (ffplay), or pass --player CMD. "
                    "You can also place an executable ffplay next to adb-fzf."
                ),
            )
        return [executable] + list(DEFAULT_FFPLAY_ARGS)

    def custom_command(self, player):
        try:
            parts = shlex.split(player)
        except ValueError as exc:
            raise UsageError("Invalid --player command: {}".format(exc))
        if not parts:
            raise UsageError("--player must not be empty.")
        executable = self._which(parts[0])
        if not executable:
            raise MissingBinaryError(
                "Video player not found: {}.".format(parts[0]),
                hint="Install it, or pass a valid --player command.",
            )
        args = list(parts[1:])
        if "-" not in args:
            args.append("-")
        return [executable] + args

    def command(self, player=None):
        if player is not None:
            return self.custom_command(player)
        return self.default_command()
