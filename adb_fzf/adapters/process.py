"""Thin subprocess wrapper shared by the adapters."""

import subprocess
from typing import NamedTuple


class RunResult(NamedTuple):
    returncode: int
    stdout: object = ""
    stderr: object = ""


def run_process(cmd, input_text=None, binary=False, capture=True, timeout=None):
    """Run a command and return a RunResult.

    - binary=True captures stdout as bytes (for screenshots).
    - capture=False lets the child inherit stdout/stderr (for logcat, raw adb).
    - timeout kills the process and returns exit code 124 on expiry.
    """
    try:
        if not capture:
            proc = subprocess.run(
                cmd, input=input_text, text=not binary, timeout=timeout
            )
            return RunResult(proc.returncode)
        if binary:
            proc = subprocess.run(
                cmd,
                input=input_text.encode() if input_text is not None else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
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
            timeout=timeout,
        )
        return RunResult(proc.returncode, proc.stdout, proc.stderr)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or (b"" if binary else "")
        stderr = exc.stderr or (b"" if binary else "")
        if binary:
            if isinstance(stdout, str):
                stdout = stdout.encode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
        else:
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
        message = "command timed out after {} seconds".format(timeout)
        combined = "{}: {}".format(message, stderr).strip()
        return RunResult(124, stdout, combined)
