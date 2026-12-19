import unittest

from adb_fzf.parsers.debug import parse_foreground_activity, parse_pid
from adb_fzf.parsers.device_info import (
    build_device_info,
    parse_getprop,
    parse_ip_address,
    parse_wm_size,
)
from adb_fzf.parsers.devices import format_devices, online_devices, parse_devices
from adb_fzf.parsers.packages import (
    Permission,
    parse_package_paths,
    parse_packages,
    parse_runtime_permissions,
)

DEVICES_OUTPUT = """\
* daemon not running; starting now at tcp:5037
* daemon started successfully
List of devices attached
emulator-5554\tdevice
192.168.1.20:5555\tdevice
R58M123\tunauthorized
old-phone\toffline

"""


class DeviceParserTests(unittest.TestCase):
    def test_parse_devices(self):
        devices = parse_devices(DEVICES_OUTPUT)
        self.assertEqual(
            devices,
            [
                ("emulator-5554", "device"),
                ("192.168.1.20:5555", "device"),
                ("R58M123", "unauthorized"),
                ("old-phone", "offline"),
            ],
        )

    def test_parse_empty(self):
        self.assertEqual(parse_devices("List of devices attached\n"), [])

    def test_no_permissions_state(self):
        devices = parse_devices("List of devices attached\nABC\tno permissions (user in plugdev group)\n")
        self.assertEqual(devices, [("ABC", "no permissions")])

    def test_format_preserves_old_display(self):
        devices = parse_devices("List of devices attached\nemulator-5554\tdevice\n")
        self.assertEqual(format_devices(devices), ["emulator-5554 (device)"])

    def test_online_devices_filters(self):
        devices = parse_devices("List of devices attached\nA\tdevice\nB\toffline\n")
        self.assertEqual([d.serial for d in online_devices(devices)], ["A"])


class PackageParserTests(unittest.TestCase):
    def test_parse_packages(self):
        output = "package:com.example.one\npackage:com.example.two\n\n"
        self.assertEqual(parse_packages(output), ["com.example.one", "com.example.two"])

    def test_parse_packages_plain_lines(self):
        self.assertEqual(parse_packages("com.example.one\n"), ["com.example.one"])

    def test_parse_package_paths(self):
        output = (
            "package:/data/app/com.example.one-1/base.apk\n"
            "package:/data/app/com.example.one-1/split_config.arm64.apk\n"
        )
        self.assertEqual(
            parse_package_paths(output),
            [
                "/data/app/com.example.one-1/base.apk",
                "/data/app/com.example.one-1/split_config.arm64.apk",
            ],
        )

    def test_parse_package_paths_empty(self):
        self.assertEqual(parse_package_paths(""), [])

    def test_parse_runtime_permissions_only_reads_runtime_section(self):
        output = """\
Packages:
  Package [com.example.one] (abc123):
    declared permissions:
      android.permission.CAMERA: granted=true
    install permissions:
      android.permission.INTERNET: granted=true
    runtime permissions:
      android.permission.CAMERA: granted=false, flags=[ USER_SET ]
      android.permission.POST_NOTIFICATIONS: granted=true, flags=[ USER_SET ]
    User 0: ceDataInode=123
"""
        self.assertEqual(
            parse_runtime_permissions(output),
            [
                Permission("android.permission.CAMERA", False),
                Permission("android.permission.POST_NOTIFICATIONS", True),
            ],
        )

    def test_parse_runtime_permissions_none(self):
        self.assertEqual(parse_runtime_permissions("Package [com.a]\n"), [])


class DeviceInfoParserTests(unittest.TestCase):
    GETPROP = """\
[ro.product.model]: [Pixel 9]
[ro.product.manufacturer]: [Google]
[ro.build.version.release]: [15]
[ro.build.version.sdk]: [35]
[ro.serialno]: [ABC123]
"""

    def test_parse_getprop(self):
        props = parse_getprop(self.GETPROP)
        self.assertEqual(props["ro.product.model"], "Pixel 9")
        self.assertEqual(props["ro.build.version.sdk"], "35")

    def test_parse_wm_size_physical(self):
        self.assertEqual(parse_wm_size("Physical size: 1080x2400\n"), (1080, 2400))

    def test_parse_wm_size_override_wins(self):
        output = "Physical size: 1080x2400\nOverride size: 720x1600\n"
        self.assertEqual(parse_wm_size(output), (720, 1600))

    def test_parse_ip_from_addr(self):
        output = "11: wlan0: <BROADCAST,MULTICAST,UP>\n    inet 192.168.1.20/24 brd 192.168.1.255 scope global wlan0\n"
        self.assertEqual(parse_ip_address(output), "192.168.1.20")

    def test_parse_ip_from_route(self):
        output = "default via 192.168.1.1 dev wlan0 proto dhcp src 192.168.1.20 metric 300\n"
        self.assertEqual(parse_ip_address(output), "192.168.1.20")

    def test_parse_ip_none(self):
        self.assertIsNone(parse_ip_address("no address here"))

    def test_build_device_info(self):
        info = build_device_info(
            parse_getprop(self.GETPROP),
            size=(1080, 2400),
            ip="192.168.1.20",
        )
        self.assertEqual(info["Model"], "Pixel 9")
        self.assertEqual(info["Android version"], "15")
        self.assertEqual(info["API level"], "35")
        self.assertEqual(info["Resolution"], "1080x2400")
        self.assertEqual(info["IP address"], "192.168.1.20")
        self.assertEqual(info["Serial"], "ABC123")


class DebugParserTests(unittest.TestCase):
    def test_parse_pid(self):
        self.assertEqual(parse_pid("1234\n"), "1234")
        self.assertEqual(parse_pid("1234 5678\n"), "1234")
        self.assertIsNone(parse_pid("\n"))
        self.assertIsNone(parse_pid("not a pid"))

    def test_parse_resumed_activity(self):
        output = (
            "  topResumedActivity=ActivityRecord{abc123 u0 com.example.one/.MainActivity t42}\n"
        )
        self.assertEqual(parse_foreground_activity(output), "com.example.one/.MainActivity")

    def test_parse_m_resumed_activity(self):
        output = "    mResumedActivity: ActivityRecord{123 u0 com.example.two/com.example.two.Home t9}\n"
        self.assertEqual(
            parse_foreground_activity(output),
            "com.example.two/com.example.two.Home",
        )

    def test_parse_window_focus_fallback(self):
        output = "  mCurrentFocus=Window{abc u0 com.example.three/com.example.three.Main}\n"
        self.assertEqual(
            parse_foreground_activity(output),
            "com.example.three/com.example.three.Main",
        )

    def test_parse_foreground_activity_none(self):
        self.assertIsNone(parse_foreground_activity("nothing useful"))


if __name__ == "__main__":
    unittest.main()
