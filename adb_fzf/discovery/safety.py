"""Risk assessment for ADB commands.

ADB can wipe data, uninstall apps, reboot devices and flash images. The
classifier is rule based and names only what it knows, so an unknown
command is treated as safe and runs normally.
"""

import shlex

# Host commands that change the device or the development machine.
_HOST_RISK = {
    "uninstall": "uninstalls a package and removes its data",
    "sideload": "flashes an OTA package",
    "reboot": "reboots the device",
    "root": "restarts adbd with root permissions",
    "unroot": "restarts adbd without root permissions",
    "remount": "remounts system partitions read-write",
    "disable-verity": "disables dm-verity",
    "enable-verity": "changes dm-verity state",
    "emu": "sends a console command to the emulator",
    "tcpip": "restarts adbd to listen on TCP",
    "usb": "restarts adbd to listen on USB",
    "reconnect": "kicks the current device connection",
    "wait-for-disconnect": "waits for the device to disconnect",
}

# Device-side tools whose subcommands change state. The first element is
# the device tool, the second is the subcommand or "*" for the whole tool.
_SHELL_RISK = {
    ("pm", "clear"): "clears all app data",
    ("pm", "uninstall"): "uninstalls a package",
    ("pm", "install"): "installs a package",
    ("pm", "install-existing"): "installs an existing package for a user",
    ("pm", "grant"): "changes app permissions",
    ("pm", "revoke"): "changes app permissions",
    ("pm", "reset-permissions"): "resets runtime permissions",
    ("pm", "set-permission-flags"): "changes permission flags",
    ("pm", "clear-permission-flags"): "changes permission flags",
    ("pm", "set-permission-enforced"): "changes permission enforcement",
    ("pm", "disable"): "disables a package or component",
    ("pm", "disable-user"): "disables a package for a user",
    ("pm", "disable-until-used"): "disables a package until used",
    ("pm", "enable"): "enables a package or component",
    ("pm", "hide"): "hides a package",
    ("pm", "unhide"): "unhides a package",
    ("pm", "suspend"): "suspends a package",
    ("pm", "unsuspend"): "unsuspends a package",
    ("pm", "uninstall-system-updates"): "removes system app updates",
    ("pm", "set-installer"): "changes the installer package",
    ("pm", "set-home-activity"): "changes the default home activity",
    ("pm", "set-install-location"): "changes the default install location",
    ("pm", "remove-user"): "removes a user and its data",
    ("pm", "create-user"): "creates a user",
    ("pm", "set-user-restriction"): "changes user restrictions",
    ("pm", "archive"): "archives a package",
    ("pm", "request-unarchive"): "requests package unarchival",
    ("pm", "delete-dexopt"): "deletes dexopt artifacts",
    ("am", "force-stop"): "stops a running app",
    ("am", "kill"): "kills app processes",
    ("am", "clear"): "clears app data",
    ("am", "set-debug-app"): "changes app debugging state",
    ("settings", "put"): "changes a system setting",
    ("settings", "delete"): "deletes a system setting",
    ("settings", "reset"): "resets a system setting",
    ("svc", "*"): "changes radio or Wi-Fi state",
    ("input", "*"): "sends input events",
    ("screenrecord", "*"): "records the screen",
    ("monkey", "*"): "runs a random event stream",
    ("rm", "*"): "deletes files on the device",
    ("rmdir", "*"): "deletes directories on the device",
    ("mv", "*"): "moves files on the device",
    ("dd", "*"): "writes raw blocks on the device",
    ("flash", "*"): "flashes an image",
    ("wipe", "*"): "wipes device data",
    ("format", "*"): "formats a filesystem",
    ("reboot", "*"): "reboots the device",
    ("setprop", "*"): "changes a system property",
    ("stop", "*"): "stops a system service",
    ("start", "*"): "starts a system service",
    ("appops", "set"): "changes app operation permissions",
    ("content", "delete"): "deletes content provider data",
}

_SHELL_DELETE_TOOLS = (
    "rm", "rmdir", "dd", "flash", "wipe", "format", "reboot",
)

# Host commands that may write files or run a job even when given --help.
_PROBE_UNSAFE = {
    "keygen", "bugreport", "backup", "restore",
}


def assess(args):
    """Return a Risk object for an ADB argument list."""
    tokens = [str(item) for item in args]
    if not tokens:
        return Risk(False)
    head = tokens[0].split(":")[0]
    if head in _HOST_RISK:
        return Risk(True, _HOST_RISK[head])
    if head in ("shell", "exec-out"):
        rest = [token for token in tokens[1:] if not token.startswith("-")]
        if not rest:
            return Risk(False)
        tool = rest[0]
        sub = rest[1] if len(rest) > 1 else ""
        reason = _SHELL_RISK.get((tool, sub))
        if reason is not None:
            return Risk(True, "{}: {}".format(tool, reason))
        reason = _SHELL_RISK.get((tool, "*"))
        if reason is not None:
            return Risk(True, "{}: {}".format(tool, reason))
        if tool in _SHELL_DELETE_TOOLS:
            return Risk(True, "runs {} on the device".format(tool))
        # "cmd <service> <action>" can change state. Treat read-only list
        # style actions as safe, and other write-like actions as risky.
        if tool == "cmd" and sub not in ("", "-l") and len(rest) > 2:
            action = rest[2]
            if action not in ("list", "get", "help", "-l"):
                return Risk(
                    True,
                    "cmd {} {} changes device state".format(sub, action),
                )
    return Risk(False)


class Risk:
    __slots__ = ("destructive", "reason")

    def __init__(self, destructive, reason=""):
        self.destructive = bool(destructive)
        self.reason = reason or ""

    def __bool__(self):
        return self.destructive

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Risk({}, {!r})".format(self.destructive, self.reason)


def is_destructive(args):
    """Return True when the argument list can change or delete data."""
    return assess(args).destructive


def is_safe_to_probe(args):
    """True when running ``<args> --help`` should not change state."""
    tokens = [str(item) for item in args]
    if not tokens or is_destructive(tokens):
        return False
    head = tokens[0].split(":")[0]
    return head not in _PROBE_UNSAFE


def format_command(args, serial=None):
    """Render an argument list as a copy-pasteable shell command."""
    parts = ["adb"]
    if serial:
        parts.extend(["-s", serial])
    parts.extend(str(item) for item in args)
    return shlex.join(parts)


def format_array(args, serial=None):
    """Render the exact argument array using JSON list syntax."""
    import json

    parts = ["adb"]
    if serial:
        parts.extend(["-s", serial])
    parts.extend(str(item) for item in args)
    return json.dumps(parts)
