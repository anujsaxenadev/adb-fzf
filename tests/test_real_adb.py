"""Read-only integration tests against the installed ADB binary.

These tests run only when adb is on PATH. Device tests run only when an
online device or emulator is available and never change device state.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from adb_fzf.adapters.adb import AdbClient
from adb_fzf.discovery.cache import DiscoveryCache
from adb_fzf.discovery.device import DeviceDiscovery
from adb_fzf.discovery.source import AdbCapabilityDiscovery
from adb_fzf.parsers.devices import online_devices

ADB = shutil.which("adb")


@unittest.skipUnless(ADB, "adb is not installed")
class RealAdbTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cache = DiscoveryCache(directory=self._tmp.name)
        self.discovery = AdbCapabilityDiscovery(
            executable=ADB, cache=self.cache
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_discover_real_top_level_catalog(self):
        catalog = self.discovery.catalog(refresh=True)
        self.assertTrue(catalog.adb_version)
        self.assertGreater(len(catalog.commands), 10)
        names = {command.name for command in catalog.commands}
        self.assertIn("devices", names)
        self.assertIn("install", names)
        self.assertIn("shell", names)
        rows = catalog.inventory()
        self.assertEqual(len(rows), len(catalog.commands))
        self.assertEqual(sum(catalog.classifications().values()), len(rows))
        self.assertTrue(any(row["options"] > 0 for row in rows))

    def test_real_adb_help_comes_from_actual_binary(self):
        result = subprocess.run(
            [ADB, "--help"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", timeout=10,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("Android Debug Bridge", result.stdout)
        catalog = self.discovery.catalog(refresh=True)
        self.assertGreater(len(catalog.global_options), 0)

    def test_real_adb_cache_round_trip(self):
        first = self.discovery.catalog(refresh=True)
        self.assertTrue(first.commands)
        second = AdbCapabilityDiscovery(
            executable=ADB, cache=self.cache
        ).catalog()
        self.assertEqual(len(second.commands), len(first.commands))
        self.assertEqual(second.adb_version, first.adb_version)

    def test_online_device_read_only_if_present(self):
        adb = AdbClient(executable=ADB)
        devices = online_devices(adb.devices())
        if not devices:
            self.skipTest("No online Android device or emulator")
        serial = devices[0].serial
        discovery = DeviceDiscovery(
            executable=ADB, serial=serial, timeout=5.0
        )
        tools = discovery.shell_tools()
        self.assertTrue(any(tool in tools for tool in ("sh", "pm", "ls")))
        result = adb.shell(
            "getprop", "ro.product.model", serial=serial, check=False
        )
        self.assertIsInstance(result.stdout, str)


if __name__ == "__main__":
    unittest.main()
