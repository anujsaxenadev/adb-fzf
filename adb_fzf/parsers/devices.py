"""Parser for `adb devices` output."""

from typing import List, NamedTuple


class Device(NamedTuple):
    serial: str
    state: str


def parse_devices(output):
    """Parse `adb devices` text into a list of Device entries.

    Header lines, daemon messages and blank lines are ignored.
    """
    devices = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        if state == "no" and len(parts) > 2 and parts[2].startswith("permissions"):
            state = "no permissions"
        devices.append(Device(serial, state))
    return devices


def format_devices(devices):
    """Format devices for display in the picker (old adb-fzf format)."""
    return ["{} ({})".format(d.serial, d.state) for d in devices]


def online_devices(devices):
    """Return only devices that are ready to use."""
    return [d for d in devices if d.state == "device"]
