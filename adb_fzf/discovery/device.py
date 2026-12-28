"""Device-side discovery for ``adb shell`` commands.

ADB help describes only host commands. On the device, most tools print
their own usage text when asked. This module collects that text with a
timeout, because a few tools wait for input instead of printing help.

Nothing here assumes one Android version. All lists come from the device:
``ls /system/bin`` for tools, ``cmd -l`` and ``dumpsys -l`` for services.
"""

import re

from .models import CommandMetadata
from .parser import parse_choice_list, parse_generic_help
from .safety import is_destructive
from .source import SubprocessHelpRunner

_NAME = re.compile(r"^[\w.+-]+$")


class DeviceDiscovery:
    def __init__(self, executable="adb", serial=None, runner=None,
                 timeout=2.5):
        self.serial = serial
        self._runner = runner or SubprocessHelpRunner(executable, timeout=timeout)

    def _run(self, args):
        cmd = (["-s", self.serial] if self.serial else []) + list(args)
        return self._runner.run(cmd)

    def _shell(self, args, timeout=None):
        return self._runner.run(
            (["-s", self.serial] if self.serial else [])
            + ["shell"] + list(args),
            timeout=timeout,
        )

    # -- tool and service inventories -------------------------------------

    def shell_tools(self):
        """List executables in /system/bin on the connected device."""
        result = self._shell(["ls", "/system/bin"])
        names = []
        for line in (result.stdout or "").splitlines():
            name = line.strip()
            if not name or not _NAME.match(name):
                continue
            names.append(name)
        return sorted(set(names))

    @staticmethod
    def _service_names(text):
        names = parse_choice_list(text)
        if names:
            return names
        # Some Android releases print "cmd -l" as one space-separated
        # line instead of one name per line.
        names = []
        for line in (text or "").splitlines():
            for token in line.split():
                if _NAME.match(token) and token != "Currently":
                    names.append(token)
        return sorted(set(names))

    def services(self):
        """List system services reported by ``cmd -l``."""
        return self._service_names(self._shell(["cmd", "-l"]).stdout)

    def dumpsys_services(self):
        """List services that ``dumpsys -l`` reports."""
        return self._service_names(self._shell(["dumpsys", "-l"]).stdout)

    # -- help probing ------------------------------------------------------

    def tool_help(self, tokens, allow_risky=False):
        """Return parsed help for one device tool, or ``None``."""
        tokens = [str(token) for token in tokens]
        if not tokens:
            return None
        if not allow_risky and is_destructive(["shell"] + tokens):
            return None
        for suffix in (["help"], ["--help"], ["-h"]):
            result = self._shell(tokens + suffix)
            text = (result.stdout or "").strip()
            if self._usable(result) and text:
                document = parse_generic_help(text, source="device-help")
                if document.commands:
                    return document
        return None

    @staticmethod
    def _usable(result):
        # Some tools print complete help and still exit non-zero, so only
        # the text decides: a timeout or an error message is not help.
        if getattr(result, "timed_out", False):
            return False
        text = (result.stdout or "").strip()
        if not text:
            return False
        lowered = text.lower()
        if "waiting for device" in lowered:
            return False
        if "error:" in lowered and "usage" not in lowered and "commands" not in lowered:
            return False
        markers = (
            "usage", "options:", "commands:", "supported sub-commands",
            "available commands", "help",
        )
        if any(marker in lowered for marker in markers):
            return True
        lines = [line for line in text.splitlines() if line.strip()]
        if len(lines) > 1 and any(
            line.startswith((" ", "\t")) for line in lines[1:]
        ):
            return True
        return False

    def children(self, tokens):
        """Discover child commands for a ``shell`` command path."""
        tokens = [str(token) for token in tokens]
        if tokens == ["cmd"]:
            return _children_from_names(self.services(), "device-help")
        if tokens == ["dumpsys"]:
            return _children_from_names(
                self.dumpsys_services(), "device-help"
            )
        if not tokens:
            return _children_from_names(self.shell_tools(), "device-help")
        document = self.tool_help(tokens)
        if document is None:
            return []
        children = [command for command in document.commands if command.name]
        for child in children:
            child.group = " ".join(tokens)
            child.source = "device-help"
        return children


def _children_from_names(names, source):
    children = []
    for name in names:
        children.append(CommandMetadata(
            name=name,
            description="Discovered on the device",
            synopsis=name,
            source=source,
            help_available=True,
        ))
    return children
