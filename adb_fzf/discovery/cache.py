"""Versioned on-disk cache for discovered command metadata."""

import json
import os
import tempfile

from .models import SCHEMA_VERSION, Catalog

CACHE_FILE = "discovery.json"


def default_cache_dir():
    override = os.environ.get("ADB_FZF_CACHE_DIR")
    if override:
        return override
    base = os.environ.get("XDG_CACHE_HOME")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "adb-fzf")


class DiscoveryCache:
    """Stores one catalog per ADB binary identity.

    The key covers the binary path, its modification time and size, and
    the reported ADB versions, so an upgrade invalidates the cache. A
    corrupt or outdated file is ignored, never fatal.
    """

    def __init__(self, directory=None, schema=SCHEMA_VERSION):
        self.directory = directory or default_cache_dir()
        self.schema = schema

    @property
    def path(self):
        return os.path.join(self.directory, CACHE_FILE)

    def _read(self):
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        if data.get("schema") != self.schema:
            return None
        if not isinstance(data.get("key"), str):
            return None
        if not isinstance(data.get("catalog"), dict):
            return None
        return data

    def load(self, key):
        data = self._read()
        if data is None or data["key"] != key:
            return None
        try:
            catalog = Catalog.from_dict(data["catalog"])
        except (KeyError, TypeError, ValueError):
            return None
        if catalog.schema != self.schema:
            return None
        return catalog

    def save(self, key, catalog):
        payload = {
            "schema": self.schema,
            "key": key,
            "catalog": catalog.to_dict(),
        }
        try:
            os.makedirs(self.directory, exist_ok=True)
            handle, temp = tempfile.mkstemp(dir=self.directory, prefix=".discovery-")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(payload, stream)
            os.replace(temp, self.path)
        except OSError:
            # A cache is an optimization; never fail a command because of it.
            return False
        return True

    def clear(self):
        try:
            os.remove(self.path)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return False
