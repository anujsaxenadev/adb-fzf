"""ADB execution adapter.

This is the only module that knows how to invoke the adb binary.
Parsers handle output text. Commands handle user intent.
"""

import shutil

from ..discovery.safety import format_array, format_command
from ..errors import AdbError, AdbFzfError, MissingBinaryError
from ..parsers.devices import parse_devices
from .process import RunResult, run_process
from .stream import PipelineResult, run_pipeline


class AdbClient:
    def __init__(self, executable="adb", runner=None, which=shutil.which,
                 streamer=None):
        self.executable = executable
        self._runner = runner or run_process
        self._which = which
        self._streamer = streamer or run_pipeline

    def ensure_available(self):
        """Raise MissingBinaryError if adb is not on PATH."""
        path = self._which(self.executable)
        if not path:
            raise MissingBinaryError(
                "adb binary not found.",
                hint="Install Android platform-tools and add adb to PATH.",
            )
        return path

    def build_command(self, args, serial=None):
        """Return the adb command line with optional `-s SERIAL`."""
        cmd = [self.executable]
        if serial:
            cmd.extend(["-s", serial])
        cmd.extend(str(a) for a in args)
        return cmd

    def run(self, args, serial=None, check=True, binary=False, capture=True,
            timeout=None):
        """Run adb with optional `-s SERIAL` and return a RunResult."""
        cmd = self.build_command(args, serial)
        kwargs = {
            "input_text": None, "binary": binary, "capture": capture,
        }
        if timeout is not None:
            kwargs["timeout"] = timeout
        result = self._runner(cmd, **kwargs)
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

    def stream(self, args, player_cmd, serial=None):
        """Pipe adb's stdout into a video player and return a PipelineResult."""
        cmd = self.build_command(args, serial)
        try:
            return self._streamer(cmd, list(player_cmd))
        except OSError as exc:
            raise AdbFzfError(
                "Could not start screen mirroring.",
                hint=str(exc) or None,
            )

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


class DryRunAdb:
    """ADB adapter that prints argument arrays and never runs adb.

    It returns small, safe synthetic outputs for handlers that parse the
    result of a read or success message. No local files are written.
    """

    def __init__(self, backend, out=print):
        self._backend = backend
        self._out = out
        self.executable = getattr(backend, "executable", "adb")
        self.commands = []

    def ensure_available(self):
        return self._backend.ensure_available()

    def build_command(self, args, serial=None):
        return self._backend.build_command(args, serial)

    def _show(self, args, serial=None):
        argv = [str(item) for item in args]
        self.commands.append((argv, serial))
        self._out("Command: {}".format(format_command(argv, serial)))
        self._out("Argument array: {}".format(format_array(argv, serial)))
        return argv

    @staticmethod
    def _fake_stdout(argv, binary):
        if binary:
            return b""
        if argv[:1] in (["install"], ["uninstall"]):
            return "Success\n"
        if argv[:3] == ["shell", "pm", "clear"]:
            return "Success\n"
        if argv[:3] == ["shell", "pm", "path"]:
            return "package:/data/app/dry-run/base.apk\n"
        if argv[:2] == ["shell", "pidof"]:
            return "1234\n"
        if argv[:1] == ["connect"]:
            target = argv[1] if len(argv) > 1 else ""
            return "connected to {}\n".format(target)
        return ""

    def run(self, args, serial=None, check=True, binary=False, capture=True,
            timeout=None):
        argv = self._show(args, serial)
        return RunResult(0, self._fake_stdout(argv, binary), "")

    def shell(self, *args, **kwargs):
        serial = kwargs.pop("serial", None)
        check = kwargs.pop("check", True)
        return self.run(
            ["shell"] + list(args), serial=serial, check=check, **kwargs
        )

    def stream(self, args, player_cmd, serial=None):
        self._show(args, serial)
        self._out("Player: {}".format(format_array(player_cmd)))
        self._out("Dry run: stream not started.")
        return PipelineResult(0, 0, "", False, False)

    def devices(self):
        self._show(["devices"])
        return []
