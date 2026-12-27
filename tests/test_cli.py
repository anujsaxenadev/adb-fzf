import os
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "adb-fzf")

FAKE_ADB = """#!/bin/sh
echo "$@" >> "$FAKE_ADB_LOG"
case "$*" in
  "devices")
    printf 'List of devices attached\\nemulator-5554\\tdevice\\n192.168.1.20:5555\\tdevice\\n'
    ;;
  *"shell getprop")
    printf '[ro.product.model]: [Pixel 9]\\n[ro.product.manufacturer]: [Google]\\n[ro.build.version.release]: [15]\\n[ro.build.version.sdk]: [35]\\n'
    ;;
  *"shell wm size")
    printf 'Physical size: 1080x2400\\n'
    ;;
  *"shell ip -f inet addr show wlan0")
    printf '    inet 192.168.1.20/24 brd 192.168.1.255 scope global wlan0\\n'
    ;;
  *"shell pm list packages -3")
    printf 'package:com.example.one\\npackage:com.example.two\\n'
    ;;
  *"shell pm list packages")
    printf 'package:com.android.settings\\npackage:com.example.one\\n'
    ;;
  *"shell pm path com.example.one")
    printf 'package:/data/app/com.example.one-1/base.apk\\n'
    ;;
  *"shell pm clear com.example.one")
    printf 'Success\\n'
    ;;
  *"shell dumpsys package com.example.one")
    printf '    runtime permissions:\\n      android.permission.CAMERA: granted=false, flags=[ USER_SET ]\\n'
    ;;
  *"shell dumpsys activity activities")
    printf '  topResumedActivity=ActivityRecord{1 u0 com.example.one/.Main t1}\\n'
    ;;
  *"shell pidof com.example.one")
    printf '4321\\n'
    ;;
  "connect 192.168.1.30:5555")
    printf 'connected to 192.168.1.30:5555\\n'
    ;;
  *)
    printf 'ok\\n'
    ;;
esac
"""


class CliIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.bin_dir = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin_dir)
        self.log = os.path.join(self.tmp, "adb.log")
        self.adb_path = os.path.join(self.bin_dir, "adb")
        with open(self.adb_path, "w") as handle:
            handle.write(FAKE_ADB)
        os.chmod(self.adb_path, os.stat(self.adb_path).st_mode | stat.S_IEXEC)
        self.env = dict(os.environ)
        self.env["PATH"] = self.bin_dir + os.pathsep + os.path.dirname(sys.executable) + ":/usr/bin:/bin"
        self.env["FAKE_ADB_LOG"] = self.log
        self.env["ADB_FZF_CONFIG"] = os.path.join(self.tmp, "state.json")
        self.env.pop("ANDROID_SERIAL", None)

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT] + list(args),
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            cwd=self.tmp,
        )

    def logged_adb(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as handle:
            return [line.strip() for line in handle if line.strip()]

    def test_help(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        for command in ("device", "app", "debug", "file", "util", "mirror", "raw"):
            self.assertIn(command, result.stdout)

    def test_no_arguments_prints_help_when_not_interactive(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0)
        self.assertIn("usage: adb-fzf", result.stdout)
        self.assertIn("open the interactive command menu", result.stdout)

    def test_no_fzf_no_arguments_prints_help(self):
        result = self.run_cli("--no-fzf")
        self.assertEqual(result.returncode, 0)
        self.assertIn("usage: adb-fzf", result.stdout)

    def test_subcommand_help(self):
        result = self.run_cli("device", "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("connect", result.stdout)
        self.assertIn("mode", result.stdout)

    def test_device_list_non_interactive(self):
        result = self.run_cli("device", "list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("emulator-5554 (device)", result.stdout)
        self.assertIn("192.168.1.20:5555 (device)", result.stdout)

    def test_device_info_with_explicit_device(self):
        result = self.run_cli("--device", "emulator-5554", "device", "info")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Model: Pixel 9", result.stdout)
        self.assertIn("API level: 35", result.stdout)
        self.assertIn("Resolution: 1080x2400", result.stdout)
        self.assertIn("IP address: 192.168.1.20", result.stdout)
        self.assertIn("-s emulator-5554 shell getprop", self.logged_adb())

    def test_app_list_user_with_explicit_device(self):
        result = self.run_cli("--device", "emulator-5554", "app", "list", "--user")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["com.example.one", "com.example.two"])

    def test_app_clear_explicit_package(self):
        result = self.run_cli("--device", "emulator-5554", "app", "clear", "com.example.one")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Success", result.stdout)

    def test_app_pull_apk(self):
        dest = os.path.join(self.tmp, "apks")
        result = self.run_cli("--device", "emulator-5554", "app", "pull-apk", "com.example.one", dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("com.example.one-base.apk", result.stdout)
        self.assertIn(
            "-s emulator-5554 pull /data/app/com.example.one-1/base.apk {}/com.example.one-base.apk".format(dest),
            self.logged_adb(),
        )

    def test_debug_activity(self):
        result = self.run_cli("--device", "emulator-5554", "debug", "activity")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "com.example.one/.Main")

    def test_device_connect(self):
        result = self.run_cli("device", "connect", "192.168.1.30")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("connected to 192.168.1.30:5555", result.stdout)

    def test_non_interactive_multiple_devices_requires_explicit_choice(self):
        result = self.run_cli("app", "list")
        self.assertEqual(result.returncode, 1)
        self.assertIn("error:", result.stderr)

    def test_non_interactive_package_requires_argument(self):
        result = self.run_cli("--device", "emulator-5554", "app", "clear")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Interactive selection is disabled", result.stderr)

    def test_missing_adb_binary(self):
        env = dict(self.env)
        env["PATH"] = os.path.dirname(sys.executable) + ":/usr/bin:/bin"
        result = subprocess.run(
            [sys.executable, SCRIPT, "device", "list"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 127)
        self.assertIn("adb binary not found", result.stderr)

    def test_legacy_wrapper_raw_passthrough(self):
        wrapper = os.path.join(ROOT, "adb-fzf.sh")
        result = subprocess.run(
            ["bash", wrapper, "-s", "emulator-5554", "shell", "echo", "hi"],
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("-s emulator-5554 shell echo hi", self.logged_adb())

    def test_mirror_pipes_adb_stream_to_ffplay(self):
        fake_ffplay = os.path.join(self.bin_dir, "ffplay")
        player_log = os.path.join(self.tmp, "player.log")
        stream_out = os.path.join(self.tmp, "stream.bin")
        with open(fake_ffplay, "w") as handle:
            handle.write(
                "#!/bin/sh\necho \"$@\" > \"$FAKE_PLAYER_LOG\"\n"
                "cat > \"$FAKE_STREAM_OUT\"\n"
            )
        os.chmod(fake_ffplay, os.stat(fake_ffplay).st_mode | stat.S_IEXEC)
        env = dict(self.env)
        env["FAKE_PLAYER_LOG"] = player_log
        env["FAKE_STREAM_OUT"] = stream_out
        result = subprocess.run(
            [sys.executable, SCRIPT, "--device", "emulator-5554", "mirror"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            cwd=self.tmp,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "-s emulator-5554 exec-out screenrecord --bit-rate=16m --output-format=h264 -",
            self.logged_adb(),
        )
        with open(stream_out) as handle:
            self.assertEqual(handle.read(), "ok\n")
        with open(player_log) as handle:
            self.assertEqual(
                handle.read().strip(),
                "-framerate 120 -probesize 64 -loglevel panic -sync video -",
            )

    def test_mirror_custom_bit_rate_and_player(self):
        result = self.run_cli(
            "--device", "emulator-5554", "mirror", "--bit-rate", "8m", "--player", "cat"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)
        self.assertIn(
            "-s emulator-5554 exec-out screenrecord --bit-rate=8m --output-format=h264 -",
            self.logged_adb(),
        )

    def test_util_copy_uses_clipboard(self):
        fake_pbcopy = os.path.join(self.bin_dir, "pbcopy")
        with open(fake_pbcopy, "w") as handle:
            handle.write("#!/bin/sh\ncat > \"$FAKE_ADB_LOG.clip\"\n")
        os.chmod(fake_pbcopy, os.stat(fake_pbcopy).st_mode | stat.S_IEXEC)
        result = self.run_cli("util", "copy", "hello", "world")
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(self.log + ".clip") as handle:
            self.assertEqual(handle.read(), "hello world")


if __name__ == "__main__":
    unittest.main()
