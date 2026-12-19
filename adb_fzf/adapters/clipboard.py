"""Clipboard adapter. Uses the system clipboard tool when available."""

import shutil
import sys

from ..errors import AdbFzfError, MissingBinaryError
from .process import run_process


class Clipboard:
    def __init__(self, runner=None, which=shutil.which, platform=None):
        self._runner = runner or run_process
        self._which = which
        self._platform = platform or sys.platform

    def _candidates(self):
        if self._platform == "darwin":
            return [["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
        return [["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]

    def _command(self):
        for cmd in self._candidates():
            if self._which(cmd[0]):
                return cmd
        raise MissingBinaryError(
            "No clipboard tool found.",
            hint="Install pbcopy, wl-copy, xclip, or xsel.",
        )

    def copy(self, text):
        cmd = self._command()
        result = self._runner(cmd, input_text=text, binary=False, capture=True)
        if result.returncode != 0:
            raise AdbFzfError(
                "Could not copy to clipboard with {}.".format(cmd[0]),
                hint=str(result.stderr or "").strip() or None,
            )
