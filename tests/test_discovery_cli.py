import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "adb-fzf")
FIXTURES = os.path.join(ROOT, "tests", "fixtures")

FAKE_ADB = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_ADB_LOG"
case "$*" in
  "version")
    printf 'Android Debug Bridge version 1.0.41\\nVersion 99.0.0-test\\nInstalled as %s\\n' "$0"
    ;;
  "--help"|"help")
    cat "$FAKE_ADB_HELP"
    ;;
  "devices")
    printf 'List of devices attached\\nemulator-5554\\tdevice\\n'
    ;;
  "frobnicate --help")
    printf 'Frobnicate commands:\\n  frobnicate [-x] [--name NAME] TARGET\\n    run a brand new adb command\\n    -x: extra flag\\n    --name NAME: name value\\n'
    ;;
  *)
    printf 'ok\\n'
    ;;
esac
"""


class DiscoveryCliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.bin_dir = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin_dir)
        self.log = os.path.join(self.tmp, "adb.log")
        self.help_path = os.path.join(self.tmp, "adb-help.txt")
        with open(os.path.join(FIXTURES, "adb-37.0.1-help.txt")) as handle:
            base_help = handle.read()
        extra = (
            "\nextras:\n"
            " frobnicate [-x] [--name NAME] TARGET\n"
            "     run a brand new adb command\n"
            "     -x: extra flag\n"
            "     --name NAME: name value\n"
        )
        with open(self.help_path, "w") as handle:
            handle.write(base_help + extra)
        self.adb_path = os.path.join(self.bin_dir, "adb")
        with open(self.adb_path, "w") as handle:
            handle.write(FAKE_ADB)
        os.chmod(self.adb_path, os.stat(self.adb_path).st_mode | stat.S_IEXEC)
        self.env = dict(os.environ)
        self.env["PATH"] = (
            self.bin_dir + os.pathsep + os.path.dirname(sys.executable)
            + ":/usr/bin:/bin"
        )
        self.env["FAKE_ADB_LOG"] = self.log
        self.env["FAKE_ADB_HELP"] = self.help_path
        self.env["ADB_FZF_CONFIG"] = os.path.join(self.tmp, "state.json")
        self.env["ADB_FZF_CACHE_DIR"] = os.path.join(self.tmp, "cache")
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

    def test_discover_list_includes_new_and_existing_commands(self):
        result = self.run_cli("discover", "list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("frobnicate", result.stdout)
        self.assertIn("install", result.stdout)
        self.assertIn("shell", result.stdout)

    def test_discover_show_dynamic_command(self):
        result = self.run_cli("discover", "show", "frobnicate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("command: frobnicate", result.stdout)
        self.assertIn("-x", result.stdout)
        self.assertIn("--name NAME", result.stdout)
        self.assertIn("TARGET", result.stdout)
        self.assertIn("help available: yes", result.stdout)
        self.assertIn("fully discovered", result.stdout)

    def test_discover_probe_merges_command_specific_help(self):
        result = self.run_cli("discover", "probe", "frobnicate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("command-help", result.stdout)
        self.assertIn("--name NAME", result.stdout)

    def test_discover_inventory_json(self):
        result = self.run_cli("discover", "inventory", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["platform_tools"], "99.0.0-test")
        self.assertGreaterEqual(data["commands"], 41)
        self.assertGreater(data["options"], 0)
        self.assertEqual(sum(data["classifications"].values()), data["commands"])
        rows = {row["command"]: row for row in data["rows"]}
        self.assertEqual(rows["frobnicate"]["classification"], "fully discovered")
        self.assertTrue(rows["frobnicate"]["help_available"])

    def test_discover_cache_and_refresh(self):
        result = self.run_cli("discover", "cache")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("path:", result.stdout)
        self.assertIn(self.env["ADB_FZF_CACHE_DIR"], result.stdout)
        self.assertIn("schema: 2", result.stdout)
        self.assertTrue(os.path.exists(
            os.path.join(self.env["ADB_FZF_CACHE_DIR"], "discovery.json")
        ))
        refreshed = self.run_cli("discover", "refresh")
        self.assertEqual(refreshed.returncode, 0, refreshed.stderr)
        self.assertIn("Rediscovered", refreshed.stdout)

    def test_explore_version_runs_directly(self):
        result = self.run_cli("--device", "emulator-5554", "explore", "version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Command: adb version", result.stdout)
        self.assertIn("Android Debug Bridge version 1.0.41", result.stdout)
        self.assertIn("version", self.logged_adb())

    def test_explore_complete_command_runs_directly(self):
        result = self.run_cli(
            "--device", "emulator-5554", "explore", "install", "-r",
            "my app.apk",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "-s emulator-5554 install -r my app.apk", self.logged_adb()
        )

    def test_explore_incomplete_command_requires_interactive_input(self):
        result = self.run_cli("--device", "emulator-5554", "explore", "install")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Interactive selection is disabled", result.stderr)
        self.assertNotIn(
            "-s emulator-5554 install", self.logged_adb()
        )

    def test_top_level_discovered_command_dry_run(self):
        result = self.run_cli(
            "--dry-run", "--device", "emulator-5554", "frobnicate",
            "-x", "--name", "hello world", "target",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Command: adb -s emulator-5554 frobnicate", result.stdout)
        lines = [
            line for line in result.stdout.splitlines()
            if line.startswith("Argument array: ")
        ]
        self.assertEqual(len(lines), 1)
        array = json.loads(lines[0].split(": ", 1)[1])
        self.assertEqual(array, [
            "adb", "-s", "emulator-5554", "frobnicate",
            "-x", "--name", "hello world", "target",
        ])
        self.assertNotIn(
            "-s emulator-5554 frobnicate", self.logged_adb()
        )

    def test_top_level_discovered_command_with_device_equals(self):
        result = self.run_cli(
            "--device=emulator-5554", "--dry-run", "frobnicate",
            "-x", "target",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            'Argument array: ["adb", "-s", "emulator-5554", '
            '"frobnicate", "-x", "target"]',
            result.stdout,
        )

    def test_top_level_discovered_command_runs(self):
        result = self.run_cli(
            "--device", "emulator-5554", "frobnicate", "-x", "target"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "-s emulator-5554 frobnicate -x target", self.logged_adb()
        )

    def test_destructive_guard_noninteractive_and_yes(self):
        refused = self.run_cli(
            "--device", "emulator-5554", "explore", "uninstall", "com.example"
        )
        self.assertEqual(refused.returncode, 2)
        self.assertIn("needs confirmation", refused.stderr)
        self.assertIn("--yes", refused.stderr)
        self.assertNotIn(
            "-s emulator-5554 uninstall", self.logged_adb()
        )

        allowed = self.run_cli(
            "--yes", "--device", "emulator-5554", "explore", "uninstall",
            "com.example",
        )
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertIn(
            "-s emulator-5554 uninstall com.example", self.logged_adb()
        )

    def test_destructive_dry_run_warns_without_confirmation(self):
        result = self.run_cli(
            "--dry-run", "--device", "emulator-5554", "explore", "shell",
            "pm", "clear", "com.example",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Warning:", result.stdout)
        self.assertIn("Argument array:", result.stdout)
        self.assertNotIn(
            "-s emulator-5554 shell pm clear", self.logged_adb()
        )

    def test_raw_passthrough_unchanged(self):
        result = self.run_cli(
            "--device", "emulator-5554", "raw", "-s", "emulator-5554",
            "shell", "echo", "two words",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "-s emulator-5554 shell echo two words", self.logged_adb()
        )

    def test_raw_dry_run_does_not_execute(self):
        result = self.run_cli(
            "--dry-run", "raw", "-s", "emulator-5554", "shell", "echo",
            "two words",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Argument array:", result.stdout)
        self.assertIn("Dry run", result.stdout)
        self.assertNotIn("shell echo", self.logged_adb())

    def test_legacy_dry_run_clear_does_not_execute(self):
        result = self.run_cli(
            "--dry-run", "--device", "emulator-5554", "app", "clear",
            "com.example.one",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            'Argument array: ["adb", "-s", "emulator-5554", "shell", '
            '"pm", "clear", "com.example.one"]',
            result.stdout,
        )
        self.assertNotIn(
            "-s emulator-5554 shell pm clear", self.logged_adb()
        )

    def test_legacy_dry_run_without_device_does_not_require_device(self):
        result = self.run_cli(
            "--dry-run", "app", "clear", "com.example.one"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            'Argument array: ["adb", "shell", "pm", "clear", '
            '"com.example.one"]',
            result.stdout,
        )

    def test_legacy_dry_run_screenshot_does_not_write_file(self):
        target = os.path.join(self.tmp, "should-not-exist.png")
        result = self.run_cli(
            "--dry-run", "--device", "emulator-5554", "debug",
            "screenshot", target,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dry run: screenshot not written.", result.stdout)
        self.assertIn('"exec-out", "screencap", "-p"', result.stdout)
        self.assertFalse(os.path.exists(target))

    def test_legacy_dry_run_pull_apk_does_not_create_directory(self):
        dest = os.path.join(self.tmp, "apks")
        result = self.run_cli(
            "--dry-run", "--device", "emulator-5554", "app", "pull-apk",
            "com.example.one", dest,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dry run: would pull", result.stdout)
        self.assertIn('"pull"', result.stdout)
        self.assertFalse(os.path.exists(dest))

    def test_legacy_dry_run_use_device_does_not_change_state(self):
        result = self.run_cli(
            "--dry-run", "device", "use", "emulator-5554"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dry run:", result.stdout)
        self.assertFalse(os.path.exists(self.env["ADB_FZF_CONFIG"]))

    def test_legacy_dry_run_copy_does_not_touch_clipboard(self):
        result = self.run_cli("--dry-run", "util", "copy", "hello")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dry run: clipboard not changed.", result.stdout)

    def test_legacy_dry_run_mirror_does_not_stream(self):
        result = self.run_cli(
            "--dry-run", "--device", "emulator-5554", "mirror",
            "--player", "cat",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dry run: stream not started.", result.stdout)
        self.assertIn('"screenrecord"', result.stdout)
        self.assertNotIn("screenrecord", " ".join(self.logged_adb()))

    def test_invalid_command_still_reported(self):
        result = self.run_cli("bogus")
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid choice", result.stderr)

    def test_discover_show_unknown_command(self):
        result = self.run_cli("discover", "show", "not-a-command")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Unknown command", result.stderr)


if __name__ == "__main__":
    unittest.main()
