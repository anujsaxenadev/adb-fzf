"""Thin subprocess wrapper shared by the adapters."""

import subprocess
from typing import NamedTuple


class RunResult(NamedTuple):
    returncode: int
    stdout: object = ""
    stderr: object = ""


def run_process(cmd, input_text=None, binary=False, capture=True):
    """Run a command and return a RunResult.

    - binary=True captures stdout as bytes (for screenshots).
    - capture=False lets the child inherit stdout/stderr (for logcat, raw adb).
    """
    if not capture:
        proc = subprocess.run(cmd, input=input_text, text=not binary)
        return RunResult(proc.returncode)
    if binary:
        proc = subprocess.run(
            cmd,
            input=input_text.encode() if input_text is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        return RunResult(
            proc.returncode,
            proc.stdout,
            proc.stderr.decode("utf-8", errors="replace"),
        )
    proc = subprocess.run(
        cmd,
        input=input_text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
    )
    return RunResult(proc.returncode, proc.stdout, proc.stderr)
