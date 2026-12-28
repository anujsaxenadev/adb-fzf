"""Live screen mirroring command."""

from .. import builders
from ..adapters.player import VideoPlayer
from ..errors import AdbError, UsageError


def register(subparsers):
    parser = subparsers.add_parser(
        "mirror",
        help="Mirror the device screen live in a video player",
        description=(
            "Stream the device screen over adb and play it live. "
            "Uses ffplay by default; pass --player to use another player. "
            "Close the player or press Ctrl+C to stop."
        ),
    )
    parser.add_argument(
        "--bit-rate", default=builders.DEFAULT_MIRROR_BIT_RATE, metavar="RATE",
        help="screenrecord video bit rate (default: 16m)",
    )
    parser.add_argument(
        "--player", metavar="CMD",
        help="Custom player command. The H.264 stream is sent to stdin as '-'.",
    )
    parser.set_defaults(handler=_mirror)


def _mirror(ctx, args):
    bit_rate = (args.bit_rate or "").strip()
    if not bit_rate:
        raise UsageError("--bit-rate must not be empty.")
    player_cmd = VideoPlayer().command(args.player)
    serial = ctx.resolve_device()
    if not ctx.dry_run:
        ctx.out("Mirroring {} live. Close the player or press Ctrl+C to stop.".format(serial))
    result = ctx.adb.stream(
        builders.build_screenrecord_stream(bit_rate), player_cmd, serial=serial
    )
    detail = (result.source_stderr or "").strip()
    if result.source_code != 0 and not result.source_terminated:
        raise AdbError(
            "Screen mirroring failed.",
            hint=detail or "Check that screenrecord is available on the device.",
        )
    if result.player_code != 0 and not result.player_terminated:
        raise AdbError(
            "Video player exited with code {}.".format(result.player_code),
            hint=(
                None if detail
                else "Check that the player can open a window, or pass another --player command."
            ),
        )
    return 0
