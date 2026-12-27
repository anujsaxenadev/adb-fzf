import unittest

from adb_fzf import builders


class DeviceBuilderTests(unittest.TestCase):
    def test_wireless_target_adds_default_port(self):
        self.assertEqual(builders.wireless_target("192.168.1.20"), "192.168.1.20:5555")

    def test_wireless_target_keeps_explicit_port(self):
        self.assertEqual(builders.wireless_target("192.168.1.20:4444"), "192.168.1.20:4444")

    def test_wireless_target_uses_custom_port(self):
        self.assertEqual(builders.wireless_target("192.168.1.20", 4444), "192.168.1.20:4444")

    def test_connect_disconnect(self):
        self.assertEqual(builders.build_connect("1.2.3.4:5555"), ["connect", "1.2.3.4:5555"])
        self.assertEqual(builders.build_disconnect(), ["disconnect"])
        self.assertEqual(builders.build_disconnect("1.2.3.4:5555"), ["disconnect", "1.2.3.4:5555"])

    def test_usb_and_tcpip(self):
        self.assertEqual(builders.build_usb(), ["usb"])
        self.assertEqual(builders.build_tcpip(), ["tcpip", "5555"])
        self.assertEqual(builders.build_tcpip(4444), ["tcpip", "4444"])

    def test_device_info_commands(self):
        self.assertEqual(builders.build_getprop(), ["shell", "getprop"])
        self.assertEqual(builders.build_getprop("debug.layout"), ["shell", "getprop", "debug.layout"])
        self.assertEqual(builders.build_wm_size(), ["shell", "wm", "size"])
        self.assertEqual(
            builders.build_ip_addr(),
            ["shell", "ip", "-f", "inet", "addr", "show", "wlan0"],
        )


class AppBuilderTests(unittest.TestCase):
    def test_pm_list_scopes(self):
        self.assertEqual(builders.build_pm_list("all"), ["shell", "pm", "list", "packages"])
        self.assertEqual(builders.build_pm_list("user"), ["shell", "pm", "list", "packages", "-3"])
        self.assertEqual(builders.build_pm_list("system"), ["shell", "pm", "list", "packages", "-s"])

    def test_pm_list_rejects_unknown_scope(self):
        with self.assertRaises(ValueError):
            builders.build_pm_list("bogus")

    def test_install(self):
        self.assertEqual(builders.build_install("app.apk"), ["install", "-r", "app.apk"])
        self.assertEqual(
            builders.build_install("app.apk", reinstall=False),
            ["install", "app.apk"],
        )

    def test_lifecycle(self):
        self.assertEqual(builders.build_uninstall("com.a"), ["uninstall", "com.a"])
        self.assertEqual(builders.build_clear("com.a"), ["shell", "pm", "clear", "com.a"])
        self.assertEqual(builders.build_force_stop("com.a"), ["shell", "am", "force-stop", "com.a"])
        self.assertEqual(
            builders.build_launch("com.a"),
            ["shell", "monkey", "-p", "com.a", "-c", "android.intent.category.LAUNCHER", "1"],
        )

    def test_permissions_and_paths(self):
        self.assertEqual(
            builders.build_grant("com.a", "android.permission.CAMERA"),
            ["shell", "pm", "grant", "com.a", "android.permission.CAMERA"],
        )
        self.assertEqual(
            builders.build_revoke("com.a", "android.permission.CAMERA"),
            ["shell", "pm", "revoke", "com.a", "android.permission.CAMERA"],
        )
        self.assertEqual(
            builders.build_runtime_permissions_dumpsys("com.a"),
            ["shell", "dumpsys", "package", "com.a"],
        )
        self.assertEqual(builders.build_pm_path("com.a"), ["shell", "pm", "path", "com.a"])


class DebugBuilderTests(unittest.TestCase):
    def test_pidof_and_logcat(self):
        self.assertEqual(builders.build_pidof("com.a"), ["shell", "pidof", "com.a"])
        self.assertEqual(builders.build_logcat_pid("123"), ["logcat", "--pid=123"])
        self.assertEqual(
            builders.build_logcat_pid("123", ["-v", "time"]),
            ["logcat", "--pid=123", "-v", "time"],
        )

    def test_screencap_and_record(self):
        self.assertEqual(builders.build_screencap(), ["exec-out", "screencap", "-p"])
        self.assertEqual(
            builders.build_screenrecord("/sdcard/x.mp4", 5),
            ["shell", "screenrecord", "--time-limit", "5", "/sdcard/x.mp4"],
        )

    def test_screenrecord_stream(self):
        self.assertEqual(
            builders.build_screenrecord_stream(),
            ["exec-out", "screenrecord", "--bit-rate=16m", "--output-format=h264", "-"],
        )
        self.assertEqual(
            builders.build_screenrecord_stream("8m"),
            ["exec-out", "screenrecord", "--bit-rate=8m", "--output-format=h264", "-"],
        )

    def test_escape_input_text(self):
        self.assertEqual(builders.escape_input_text("hello world"), "hello%sworld")
        self.assertEqual(builders.escape_input_text("a&b;c"), "a\\&b\\;c")
        self.assertEqual(builders.escape_input_text("plain"), "plain")

    def test_input_text(self):
        self.assertEqual(
            builders.build_input_text("hi there"),
            ["shell", "input", "text", "hi%sthere"],
        )

    def test_deeplink_and_activity(self):
        self.assertEqual(
            builders.build_deeplink("myapp://home"),
            ["shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", "myapp://home"],
        )
        self.assertEqual(
            builders.build_foreground_activity(),
            ["shell", "dumpsys", "activity", "activities"],
        )


class FileAndUtilityBuilderTests(unittest.TestCase):
    def test_push_pull(self):
        self.assertEqual(builders.build_push("a.txt", "/sdcard/a.txt"), ["push", "a.txt", "/sdcard/a.txt"])
        self.assertEqual(builders.build_pull("/sdcard/a.txt"), ["pull", "/sdcard/a.txt"])
        self.assertEqual(builders.build_pull("/sdcard/a.txt", "a.txt"), ["pull", "/sdcard/a.txt", "a.txt"])

    def test_layout_bounds(self):
        on = builders.build_layout_bounds(True)
        self.assertEqual(on[0], ["shell", "setprop", "debug.layout", "true"])
        self.assertEqual(
            on[1],
            ["shell", "service", "call", "activity", "1599295570"],
        )
        off = builders.build_layout_bounds(False)
        self.assertEqual(off[0], ["shell", "setprop", "debug.layout", "false"])

    def test_animations(self):
        commands = builders.build_animations(False)
        self.assertEqual(len(commands), 3)
        self.assertIn(["shell", "settings", "put", "global", "window_animation_scale", "0"], commands)
        self.assertIn(["shell", "settings", "put", "global", "animator_duration_scale", "0"], commands)
        self.assertEqual(builders.build_animations(True)[0][-1], "1")

    def test_connectivity_toggles(self):
        self.assertEqual(builders.build_wifi(True), ["shell", "svc", "wifi", "enable"])
        self.assertEqual(builders.build_wifi(False), ["shell", "svc", "wifi", "disable"])
        self.assertEqual(
            builders.build_airplane(True),
            ["shell", "cmd", "connectivity", "airplane-mode", "enable"],
        )
        self.assertEqual(
            builders.build_airplane(False),
            ["shell", "cmd", "connectivity", "airplane-mode", "disable"],
        )

    def test_dark_mode(self):
        self.assertEqual(builders.build_dark_mode("on"), ["shell", "cmd", "uimode", "night", "yes"])
        self.assertEqual(builders.build_dark_mode("off"), ["shell", "cmd", "uimode", "night", "no"])
        self.assertEqual(builders.build_dark_mode("auto"), ["shell", "cmd", "uimode", "night", "auto"])
        with self.assertRaises(ValueError):
            builders.build_dark_mode("toggle")

    def test_settings_get(self):
        self.assertEqual(
            builders.build_setting_get("wifi_on"),
            ["shell", "settings", "get", "global", "wifi_on"],
        )


if __name__ == "__main__":
    unittest.main()
