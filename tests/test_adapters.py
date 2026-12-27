import unittest

from adb_fzf.adapters.adb import AdbClient
from adb_fzf.adapters.clipboard import Clipboard
from adb_fzf.adapters.fzf import FzfUI, NonInteractiveUI
from adb_fzf.adapters.player import DEFAULT_FFPLAY_ARGS, VideoPlayer
from adb_fzf.adapters.process import RunResult
from adb_fzf.errors import (
    AdbError,
    AdbFzfError,
    MissingBinaryError,
    SelectionCancelled,
    SelectionError,
    UsageError,
)


class RecordingRunner:
    def __init__(self, result=None):
        self.calls = []
        self.result = result or RunResult(0, "", "")

    def __call__(self, cmd, input_text=None, binary=False, capture=True):
        self.calls.append(
            {"cmd": cmd, "input_text": input_text, "binary": binary, "capture": capture}
        )
        return self.result


class AdbClientTests(unittest.TestCase):
    def test_ensure_available_missing(self):
        client = AdbClient(which=lambda name: None)
        with self.assertRaises(MissingBinaryError) as ctx:
            client.ensure_available()
        self.assertIn("adb", ctx.exception.message)

    def test_run_prepends_serial(self):
        runner = RecordingRunner()
        client = AdbClient(runner=runner)
        client.run(["shell", "getprop"], serial="ABC")
        self.assertEqual(runner.calls[0]["cmd"], ["adb", "-s", "ABC", "shell", "getprop"])

    def test_run_without_serial(self):
        runner = RecordingRunner()
        client = AdbClient(runner=runner)
        client.run(["devices"])
        self.assertEqual(runner.calls[0]["cmd"], ["adb", "devices"])

    def test_run_raises_on_failure(self):
        runner = RecordingRunner(RunResult(1, "", "error: device offline"))
        client = AdbClient(runner=runner)
        with self.assertRaises(AdbError) as ctx:
            client.run(["shell", "ls"], serial="ABC")
        self.assertIn("device offline", ctx.exception.hint)

    def test_run_check_false_returns_result(self):
        runner = RecordingRunner(RunResult(1, "", "nope"))
        client = AdbClient(runner=runner)
        result = client.run(["shell", "ls"], check=False)
        self.assertEqual(result.returncode, 1)

    def test_shell_helper(self):
        runner = RecordingRunner()
        client = AdbClient(runner=runner)
        client.shell("pm", "clear", "com.a", serial="ABC")
        self.assertEqual(
            runner.calls[0]["cmd"],
            ["adb", "-s", "ABC", "shell", "pm", "clear", "com.a"],
        )

    def test_devices_parses_output(self):
        runner = RecordingRunner(
            RunResult(0, "List of devices attached\nemulator-5554\tdevice\n", "")
        )
        client = AdbClient(runner=runner)
        devices = client.devices()
        self.assertEqual([(d.serial, d.state) for d in devices], [("emulator-5554", "device")])

    def test_devices_error(self):
        runner = RecordingRunner(RunResult(1, "", "cannot connect to daemon"))
        client = AdbClient(runner=runner)
        with self.assertRaises(AdbError) as ctx:
            client.devices()
        self.assertIn("cannot connect to daemon", ctx.exception.hint)

    def test_stream_pipes_command_to_player(self):
        seen = []

        def streamer(source_cmd, player_cmd):
            seen.append((source_cmd, player_cmd))
            return "pipeline-result"

        client = AdbClient(runner=RecordingRunner(), streamer=streamer)
        result = client.stream(
            ["exec-out", "screenrecord", "--output-format=h264", "-"],
            ["ffplay", "-"],
            serial="ABC",
        )
        self.assertEqual(result, "pipeline-result")
        self.assertEqual(
            seen,
            [
                (
                    ["adb", "-s", "ABC", "exec-out", "screenrecord", "--output-format=h264", "-"],
                    ["ffplay", "-"],
                )
            ],
        )

    def test_stream_wraps_start_error(self):
        def streamer(source_cmd, player_cmd):
            raise OSError("exec format error")

        client = AdbClient(runner=RecordingRunner(), streamer=streamer)
        with self.assertRaises(AdbFzfError) as ctx:
            client.stream(["exec-out", "screenrecord"], ["ffplay"])
        self.assertIn("exec format error", ctx.exception.hint)

    def test_binary_and_capture_flags_are_forwarded(self):
        runner = RecordingRunner(RunResult(0, b"png", ""))
        client = AdbClient(runner=runner)
        result = client.run(["exec-out", "screencap", "-p"], binary=True)
        self.assertEqual(result.stdout, b"png")
        self.assertTrue(runner.calls[0]["binary"])

        client.run(["logcat"], capture=False, check=False)
        self.assertFalse(runner.calls[1]["capture"])


class VideoPlayerTests(unittest.TestCase):
    def test_default_uses_ffplay_from_path(self):
        player = VideoPlayer(which=lambda name: "/opt/bin/ffplay" if name == "ffplay" else None)
        self.assertEqual(player.command(), ["/opt/bin/ffplay"] + list(DEFAULT_FFPLAY_ARGS))
        self.assertEqual(
            player.command()[1:],
            ["-framerate", "120", "-probesize", "64", "-loglevel", "panic", "-sync", "video", "-"],
        )

    def test_default_falls_back_to_bundled_ffplay(self):
        player = VideoPlayer(
            which=lambda name: None,
            bundled_path="/repo/ffplay",
            executable_check=lambda path: path == "/repo/ffplay",
        )
        self.assertEqual(player.command(), ["/repo/ffplay"] + list(DEFAULT_FFPLAY_ARGS))

    def test_missing_player_raises(self):
        player = VideoPlayer(
            which=lambda name: None,
            bundled_path="/repo/ffplay",
            executable_check=lambda path: False,
        )
        with self.assertRaises(MissingBinaryError) as ctx:
            player.command()
        self.assertIn("ffplay", ctx.exception.message)
        self.assertIn("--player", ctx.exception.hint)

    def test_custom_player_appends_stdin_dash(self):
        player = VideoPlayer(
            which=lambda name: "/usr/bin/mpv" if name == "mpv" else None,
            bundled_path=None,
        )
        self.assertEqual(player.command("mpv --no-cache"), ["/usr/bin/mpv", "--no-cache", "-"])

    def test_custom_player_keeps_explicit_dash(self):
        player = VideoPlayer(
            which=lambda name: "/usr/bin/mpv" if name == "mpv" else None,
            bundled_path=None,
        )
        self.assertEqual(player.command("mpv --no-cache -"), ["/usr/bin/mpv", "--no-cache", "-"])

    def test_custom_player_splits_quoted_arguments(self):
        player = VideoPlayer(
            which=lambda name: "/usr/bin/ffplay" if name == "ffplay" else None,
            bundled_path=None,
        )
        self.assertEqual(
            player.command('ffplay -window_title "My Phone"'),
            ["/usr/bin/ffplay", "-window_title", "My Phone", "-"],
        )

    def test_custom_player_missing_binary(self):
        player = VideoPlayer(which=lambda name: None, bundled_path=None)
        with self.assertRaises(MissingBinaryError):
            player.command("mpv -")

    def test_custom_player_empty_or_invalid(self):
        player = VideoPlayer(which=lambda name: "/usr/bin/mpv", bundled_path=None)
        for value in ("", "   "):
            with self.assertRaises(UsageError):
                player.command(value)
        with self.assertRaises(UsageError):
            player.command('mpv "unclosed')


class FzfUiTests(unittest.TestCase):
    def test_single_item_returns_without_fzf(self):
        ui = FzfUI(which=lambda name: None)
        self.assertEqual(ui.pick(["only"]), "only")

    def test_empty_items_raises(self):
        ui = FzfUI(which=lambda name: None)
        with self.assertRaises(SelectionError):
            ui.pick([])

    def test_missing_fzf_raises(self):
        ui = FzfUI(which=lambda name: None)
        with self.assertRaises(MissingBinaryError) as ctx:
            ui.pick(["a", "b"])
        self.assertIn("fzf", ctx.exception.message)

    def test_pick_runs_fzf_with_items(self):
        runner = RecordingRunner(RunResult(0, "b\n", ""))
        ui = FzfUI(runner=runner, which=lambda name: "/usr/bin/fzf")
        selected = ui.pick(["a", "b"], prompt="Pick", header="Header", query="q")
        self.assertEqual(selected, "b")
        call = runner.calls[0]
        self.assertEqual(call["cmd"][0], "fzf")
        self.assertIn("Pick> ", call["cmd"])
        self.assertIn("Header", call["cmd"])
        self.assertEqual(call["input_text"], "a\nb\n")

    def test_pick_cancelled(self):
        runner = RecordingRunner(RunResult(130, "", ""))
        ui = FzfUI(runner=runner, which=lambda name: "/usr/bin/fzf")
        with self.assertRaises(SelectionCancelled):
            ui.pick(["a", "b"])

    def test_pick_no_match_cancelled(self):
        runner = RecordingRunner(RunResult(1, "", ""))
        ui = FzfUI(runner=runner, which=lambda name: "/usr/bin/fzf")
        with self.assertRaises(SelectionCancelled):
            ui.pick(["a", "b"])

    def test_pick_fzf_error(self):
        runner = RecordingRunner(RunResult(2, "", "bad option"))
        ui = FzfUI(runner=runner, which=lambda name: "/usr/bin/fzf")
        with self.assertRaises(AdbFzfError) as ctx:
            ui.pick(["a", "b"])
        self.assertIn("bad option", ctx.exception.hint)


class NonInteractiveUiTests(unittest.TestCase):
    def test_single_item_ok(self):
        self.assertEqual(NonInteractiveUI().pick(["only"]), "only")

    def test_multiple_items_raises_with_hint(self):
        with self.assertRaises(SelectionError) as ctx:
            NonInteractiveUI().pick(["a", "b"])
        self.assertIn("--device", ctx.exception.hint)

    def test_empty_raises(self):
        with self.assertRaises(SelectionError):
            NonInteractiveUI().pick([])


class ClipboardTests(unittest.TestCase):
    def test_copy_uses_pbcopy_on_macos(self):
        runner = RecordingRunner()
        clip = Clipboard(runner=runner, which=lambda name: "/usr/bin/" + name, platform="darwin")
        clip.copy("hello")
        self.assertEqual(runner.calls[0]["cmd"], ["pbcopy"])
        self.assertEqual(runner.calls[0]["input_text"], "hello")

    def test_copy_falls_back_to_wl_copy(self):
        runner = RecordingRunner()
        clip = Clipboard(runner=runner, which=lambda name: "/usr/bin/wl-copy" if name == "wl-copy" else None, platform="linux")
        clip.copy("hello")
        self.assertEqual(runner.calls[0]["cmd"], ["wl-copy"])

    def test_no_clipboard_tool(self):
        clip = Clipboard(which=lambda name: None, platform="linux")
        with self.assertRaises(MissingBinaryError):
            clip.copy("hello")

    def test_clipboard_failure(self):
        runner = RecordingRunner(RunResult(1, "", "no display"))
        clip = Clipboard(runner=runner, which=lambda name: "/bin/pbcopy", platform="darwin")
        with self.assertRaises(AdbFzfError) as ctx:
            clip.copy("hello")
        self.assertIn("no display", ctx.exception.hint)


if __name__ == "__main__":
    unittest.main()
