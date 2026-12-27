import os
import sys
import tempfile
import unittest

from adb_fzf.adapters.player import VideoPlayer
from adb_fzf.adapters.stream import run_pipeline

PY = sys.executable


class PipelineTests(unittest.TestCase):
    def test_pipes_source_output_to_player(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.bin")
            source = [PY, "-c", "import sys; sys.stdout.write('video-bytes')"]
            sink = [
                PY, "-c",
                "import sys; open(sys.argv[1], 'wb').write(sys.stdin.buffer.read())",
                out,
            ]
            result = run_pipeline(source, sink)
            self.assertEqual(result.source_code, 0)
            self.assertEqual(result.player_code, 0)
            self.assertFalse(result.source_terminated)
            self.assertFalse(result.player_terminated)
            with open(out) as handle:
                self.assertEqual(handle.read(), "video-bytes")

    def test_captures_source_stderr_and_exit_code(self):
        source = [
            PY, "-c",
            "import sys; sys.stderr.write('error: no screenrecord'); sys.exit(1)",
        ]
        sink = [PY, "-c", "import sys; sys.stdin.buffer.read()"]
        result = run_pipeline(source, sink)
        self.assertEqual(result.source_code, 1)
        self.assertEqual(result.player_code, 0)
        self.assertIn("no screenrecord", result.source_stderr)
        self.assertFalse(result.source_terminated)

    def test_player_exit_stops_source(self):
        source = [PY, "-c", "import time; time.sleep(30)"]
        sink = [PY, "-c", "pass"]
        result = run_pipeline(source, sink, poll_interval=0.02, drain_timeout=0.2)
        self.assertEqual(result.player_code, 0)
        self.assertTrue(result.source_terminated)
        self.assertNotEqual(result.source_code, 0)

    def test_player_is_stopped_after_source_ends(self):
        source = [PY, "-c", "pass"]
        sink = [PY, "-c", "import time; time.sleep(30)"]
        result = run_pipeline(source, sink, poll_interval=0.02, drain_timeout=0.2)
        self.assertEqual(result.source_code, 0)
        self.assertTrue(result.player_terminated)
        self.assertNotEqual(result.player_code, 0)

    def test_missing_source_raises_os_error(self):
        sink = [PY, "-c", "pass"]
        with self.assertRaises(OSError):
            run_pipeline(["/nonexistent/adb-binary"], sink)

    def test_missing_player_raises_os_error_and_stops_source(self):
        source = [PY, "-c", "import time; time.sleep(30)"]
        with self.assertRaises(OSError):
            run_pipeline(source, ["/nonexistent/player-binary"], poll_interval=0.02)


class MirrorFilesTests(unittest.TestCase):
    def test_bundled_ffplay_is_executable(self):
        from adb_fzf.adapters.player import BUNDLED_FFPLAY

        self.assertTrue(os.path.isfile(BUNDLED_FFPLAY), BUNDLED_FFPLAY)
        self.assertTrue(os.access(BUNDLED_FFPLAY, os.X_OK), BUNDLED_FFPLAY)

    def test_repo_bundled_ffplay_is_visible_to_player_adapter(self):
        player = VideoPlayer(which=lambda name: None)
        self.assertEqual(player.bundled(), os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ffplay"
        ))


if __name__ == "__main__":
    unittest.main()
