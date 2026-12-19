"""Persistent state: the active device selection."""

import json
import os


def default_state_path():
    override = os.environ.get("ADB_FZF_CONFIG")
    if override:
        return override
    base = os.environ.get("XDG_CONFIG_HOME")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "adb-fzf", "state.json")


class StateStore:
    def __init__(self, path=None):
        self.path = path or default_state_path()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def get_active_device(self):
        value = self._load().get("active_device")
        return value if isinstance(value, str) and value else None

    def set_active_device(self, serial):
        data = self._load()
        data["active_device"] = serial
        directory = os.path.dirname(os.path.abspath(self.path))
        try:
            os.makedirs(directory, exist_ok=True)
            temp = self.path + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
            os.replace(temp, self.path)
        except OSError:
            # State is a convenience; failure to save must not break commands.
            pass

    def clear_active_device(self):
        data = self._load()
        data.pop("active_device", None)
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
        except OSError:
            pass
