"""Shared command context: device resolution and output handling."""

import sys

from .errors import AdbError
from .parsers.devices import format_devices, online_devices


class AppContext:
    def __init__(self, adb, ui, state, clipboard=None, stdout=None,
                 discovery=None, refresh_discovery=False, dry_run=False,
                 assume_yes=False):
        self.adb = adb
        self.ui = ui
        self.state = state
        self.clipboard = clipboard
        self.device_override = None
        self.discovery = discovery
        self.refresh_discovery = refresh_discovery
        self.dry_run = dry_run
        self.assume_yes = assume_yes
        self._stdout = stdout
        self._buffer = []
        self._catalog = None

    def catalog(self, refresh=False):
        """Return the discovered ADB catalog, cached in memory."""
        if self.discovery is None:
            raise AdbError("Command discovery is not configured.")
        if self._catalog is None or refresh:
            self._catalog = self.discovery.catalog(
                refresh=refresh or self.refresh_discovery
            )
        return self._catalog

    def enrich(self, command):
        """Merge command-specific help when the discovery engine supports it."""
        if self.discovery is None:
            return command
        enrich = getattr(self.discovery, "enrich_command", None)
        if enrich is None:
            return command
        if self._catalog is None:
            self.catalog()
        return enrich(command)

    def out(self, message=""):
        text = str(message)
        print(text, file=self._stdout or sys.stdout)
        self._buffer.append(text)

    def copy_output(self):
        if self.clipboard is None:
            raise AdbError("Clipboard is not configured.")
        self.clipboard.copy("\n".join(self._buffer))

    def confirm_destructive(self, action):
        """Ask for confirmation in an interactive terminal.

        Non-interactive scripts keep their existing behavior. --yes skips
        the prompt in interactive use as well.
        """
        if self.assume_yes or self.dry_run:
            return True
        try:
            interactive = sys.stdin.isatty()
        except Exception:
            interactive = False
        if not interactive:
            return True
        try:
            answer = input(
                "Warning: this will {}. Run it? [y/N] ".format(action)
            )
        except EOFError:
            return False
        return answer.strip().lower() in ("y", "yes")

    def resolve_device(self, explicit=None):
        """Return the target serial.

        Order: explicit argument, --device / ANDROID_SERIAL, saved active
        device, the only connected device, then fuzzy picker.
        """
        if explicit:
            return explicit
        if self.device_override:
            return self.device_override
        if self.dry_run:
            return self.state.get_active_device()

        devices = self.adb.devices()
        if not devices:
            raise AdbError(
                "No devices connected.",
                hint="Connect a device with USB, or run: adb-fzf device connect HOST",
            )

        online = online_devices(devices)
        if not online:
            lines = ", ".join(format_devices(devices))
            raise AdbError(
                "No device is online.",
                hint="Current devices: {}. Accept the USB debugging prompt or reconnect.".format(lines),
            )

        by_serial = {d.serial: d for d in online}
        active = self.state.get_active_device()
        if active and active in by_serial:
            return active

        if len(online) == 1:
            serial = online[0].serial
        else:
            selection = self.ui.pick(
                format_devices(online), prompt="Select device"
            )
            serial = selection.split()[0]
            if serial not in by_serial:
                raise AdbError("Unknown device selected: {}".format(serial))

        self.state.set_active_device(serial)
        return serial
