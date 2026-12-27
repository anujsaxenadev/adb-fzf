"""Pipe a source process's stdout into a player process's stdin."""

import subprocess
import time
from typing import NamedTuple


class PipelineResult(NamedTuple):
    source_code: int
    player_code: int
    source_stderr: str
    source_terminated: bool = False
    player_terminated: bool = False


def _terminate(process):
    """Stop a process and return True if it was still running."""
    if process.poll() is not None:
        return False
    try:
        process.terminate()
    except OSError:
        return False
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    return True


def run_pipeline(source_cmd, sink_cmd, poll_interval=0.05, drain_timeout=2.0):
    """Run source_cmd | sink_cmd and return a PipelineResult.

    The source writes media to stdout; the sink reads it from stdin.
    When the sink exits (for example, the player window is closed), the
    source is stopped. When the source ends, the sink gets a short time
    to finish reading before it is stopped. OSError (missing binary)
    propagates to the caller.
    """
    source = subprocess.Popen(
        source_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    player = None
    try:
        try:
            player = subprocess.Popen(sink_cmd, stdin=source.stdout)
        except OSError:
            _terminate(source)
            raise
        source.stdout.close()

        source_terminated = False
        player_terminated = False

        while True:
            source_code = source.poll()
            player_code = player.poll()
            if source_code is not None and player_code is not None:
                break
            if player_code is not None:
                source_terminated = _terminate(source)
                break
            if source_code is not None:
                deadline = time.monotonic() + drain_timeout
                while time.monotonic() < deadline and player.poll() is None:
                    time.sleep(poll_interval)
                if player.poll() is None:
                    player_terminated = _terminate(player)
                break
            time.sleep(poll_interval)

        source_code = source.wait()
        player_code = player.wait()
        raw_stderr = source.stderr.read() if source.stderr else b""
        if isinstance(raw_stderr, bytes):
            source_stderr = raw_stderr.decode("utf-8", errors="replace")
        else:
            source_stderr = raw_stderr or ""
        return PipelineResult(
            source_code,
            player_code,
            source_stderr,
            source_terminated,
            player_terminated,
        )
    finally:
        if player is not None and player.poll() is None:
            _terminate(player)
        if source.poll() is None:
            _terminate(source)
        for stream in (source.stdout, source.stderr):
            if stream is not None and not stream.closed:
                stream.close()
