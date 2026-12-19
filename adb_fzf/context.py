"""Shared command context: device resolution and output handling."""

import sys

from .errors import AdbError
from .parsers.devices import format_devices, online_devices


class AppContext:
    def __init__(self, adb, ui, state, clipboard=None, stdout=None):
        self.adb = adb
        self.ui = ui
        self.state = state
        self.clipboard = clipboard
        self.device_override = None
        self._stdout = stdout
        self._buffer = []

    def out(self, message=""):
        text = str(message)
        print(text, file=self._stdout or sys.stdout)
        self._buffer.append(text)

    def copy_output(self):
        if self.clipboard is None:
            raise AdbError("Clipboard is not configured.")
        self.clipboard.copy("\n".join(self._buffer))

    def resolve_device(self, explicit=None):
        """Return the target serial.

        Order: explicit argument, --device / ANDROID_SERIAL, saved active
        device, the only connected device, then fuzzy picker.
        """
        if explicit:
            return explicit
        if self.device_override:
            return self.device_override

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
