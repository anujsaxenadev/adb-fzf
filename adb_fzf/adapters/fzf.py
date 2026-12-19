"""Fuzzy-finder UI wrapper.

FzfUI runs the fzf binary when a choice is needed.
NonInteractiveUI is used with --no-fzf or when stdin is not a terminal.
"""

import shutil

from ..errors import (
    AdbFzfError,
    MissingBinaryError,
    SelectionCancelled,
    SelectionError,
)
from .process import run_process


class FzfUI:
    def __init__(self, executable="fzf", runner=None, which=shutil.which):
        self.executable = executable
        self._runner = runner or run_process
        self._which = which

    def available(self):
        return self._which(self.executable) is not None

    def ensure_available(self):
        if not self.available():
            raise MissingBinaryError(
                "fzf binary not found.",
                hint="Install fzf, or pass the value as an argument / use --device SERIAL.",
            )

    def pick(self, items, prompt="Select", header=None, query=None):
        items = [str(item) for item in items]
        if not items:
            raise SelectionError("No items to choose from.")
        if len(items) == 1:
            return items[0]
        self.ensure_available()
        cmd = [self.executable, "--prompt", prompt + "> ", "--height", "50%"]
        if header:
            cmd.extend(["--header", header])
        if query:
            cmd.extend(["--query", query])
        result = self._runner(
            cmd, input_text="\n".join(items) + "\n", binary=False, capture=True
        )
        if result.returncode in (1, 130):
            raise SelectionCancelled()
        if result.returncode != 0:
            raise AdbFzfError(
                "fzf failed with exit code {}.".format(result.returncode),
                hint=str(result.stderr or "").strip() or None,
            )
        selected = str(result.stdout or "").strip()
        if not selected:
            raise SelectionCancelled()
        return selected


class NonInteractiveUI:
    """Picker that only works when there is exactly one choice."""

    def available(self):
        return False

    def ensure_available(self):
        raise SelectionError(
            "Interactive selection is disabled.",
            hint="Pass the value as an argument, or use --device SERIAL.",
        )

    def pick(self, items, prompt="Select", header=None, query=None):
        items = [str(item) for item in items]
        if not items:
            raise SelectionError("No items to choose from.")
        if len(items) == 1:
            return items[0]
        raise SelectionError(
            "Interactive selection is disabled and there are {} choices.".format(
                len(items)
            ),
            hint="Pass the value as an argument, or use --device SERIAL.",
        )
