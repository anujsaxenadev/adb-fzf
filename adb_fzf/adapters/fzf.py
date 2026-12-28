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

    def pick_multi(self, items, prompt="Select", header=None, query=None):
        """Pick zero or more items.

        ENTER with no selection returns an empty list; ESC cancels.
        """
        items = [str(item) for item in items]
        if not items:
            return []
        self.ensure_available()
        cmd = [
            self.executable, "--prompt", prompt + "> ",
            "--height", "50%", "--multi",
        ]
        if header:
            cmd.extend(["--header", header])
        if query:
            cmd.extend(["--query", query])
        result = self._runner(
            cmd, input_text="\n".join(items) + "\n", binary=False, capture=True
        )
        if result.returncode == 130:
            raise SelectionCancelled()
        if result.returncode == 1:
            return []
        if result.returncode != 0:
            raise AdbFzfError(
                "fzf failed with exit code {}.".format(result.returncode),
                hint=str(result.stderr or "").strip() or None,
            )
        return [line for line in str(result.stdout or "").splitlines() if line]


class TextUI:
    """Numbered picker used when fzf is missing in an interactive terminal."""

    def __init__(self, input_fn=None, out=print):
        self._input = input_fn or (lambda prompt: input(prompt))
        self._out = out

    def available(self):
        return True

    def ensure_available(self):
        pass

    def pick(self, items, prompt="Select", header=None, query=None):
        items = [str(item) for item in items]
        if not items:
            raise SelectionError("No items to choose from.")
        if len(items) == 1:
            return items[0]
        if header:
            self._out(header)
        for index, item in enumerate(items, 1):
            self._out("{}) {}".format(index, item))
        while True:
            try:
                answer = self._input(
                    "{} [1-{}]: ".format(prompt, len(items))
                )
            except EOFError:
                raise SelectionCancelled()
            answer = str(answer).strip()
            if answer in ("q", "quit"):
                raise SelectionCancelled()
            if answer.isdigit() and 1 <= int(answer) <= len(items):
                return items[int(answer) - 1]
            self._out("Invalid choice: {}".format(answer))

    def pick_multi(self, items, prompt="Select", header=None, query=None):
        items = [str(item) for item in items]
        if not items:
            return []
        if header:
            self._out(header)
        for index, item in enumerate(items, 1):
            self._out("{}) {}".format(index, item))
        while True:
            try:
                answer = self._input(
                    "{} (numbers like 1,3; empty for none): ".format(prompt)
                )
            except EOFError:
                return []
            answer = str(answer).strip()
            if not answer:
                return []
            if answer in ("q", "quit"):
                raise SelectionCancelled()
            selected = []
            valid = True
            for part in answer.replace(" ", ",").split(","):
                part = part.strip()
                if not part:
                    continue
                if "-" in part:
                    bounds = part.split("-", 1)
                    if not all(bound.isdigit() for bound in bounds):
                        valid = False
                        break
                    start, end = int(bounds[0]), int(bounds[1])
                    if not (1 <= start <= end <= len(items)):
                        valid = False
                        break
                    selected.extend(range(start, end + 1))
                elif part.isdigit() and 1 <= int(part) <= len(items):
                    selected.append(int(part))
                else:
                    valid = False
                    break
            if valid:
                return [items[index - 1] for index in sorted(set(selected))]
            self._out("Invalid choice: {}".format(answer))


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

    def pick_multi(self, items, prompt="Select", header=None, query=None):
        raise SelectionError(
            "Interactive selection is disabled.",
            hint="Pass the full command, or enable interactive mode.",
        )
