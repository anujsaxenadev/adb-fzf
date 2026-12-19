"""ADB execution adapter.

This is the only module that knows how to invoke the adb binary.
Parsers handle output text. Commands handle user intent.
"""

import shutil

from ..errors import AdbError, MissingBinaryError
from ..parsers.devices import parse_devices
from .process import run_process


class AdbClient:
    def __init__(self, executable="adb", runner=None, which=shutil.which):
        self.executable = executable
        self._runner = runner or run_process
        self._which = which

    def ensure_available(self):
        """Raise MissingBinaryError if adb is not on PATH."""
        path = self._which(self.executable)
        if not path:
            raise MissingBinaryError(
                "adb binary not found.",
                hint="Install Android platform-tools and add adb to PATH.",
            )
        return path

    def run(self, args, serial=None, check=True, binary=False, capture=True):
        """Run adb with optional `-s SERIAL` and return a RunResult."""
        cmd = [self.executable]
        if serial:
            cmd.extend(["-s", serial])
        cmd.extend(str(a) for a in args)
        result = self._runner(
            cmd, input_text=None, binary=binary, capture=capture
        )
        if check and result.returncode != 0:
            detail = ""
            if capture:
                detail = str(result.stderr or result.stdout or "").strip()
            raise AdbError(
                "adb command failed: {}".format(" ".join(cmd)),
                hint=detail or None,
            )
        return result

    def shell(self, *args, **kwargs):
        """Run `adb shell <args...>`."""
        serial = kwargs.pop("serial", None)
        check = kwargs.pop("check", True)
        return self.run(["shell"] + list(args), serial=serial, check=check, **kwargs)

    def devices(self):
        """Return the list of devices reported by `adb devices`."""
        result = self.run(["devices"], check=False)
        if result.returncode != 0:
            detail = str(result.stderr or result.stdout or "").strip()
            raise AdbError(
                "Could not list ADB devices.",
                hint=detail or "Check that the adb server can start.",
            )
        return parse_devices(result.stdout)
