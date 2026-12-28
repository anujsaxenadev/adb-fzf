"""Debugging and media commands."""

import os
import time

from .. import builders
from ..errors import AdbError, UsageError
from ..parsers.debug import parse_foreground_activity, parse_pid
from .apps import _pick_package


def register(subparsers):
    parser = subparsers.add_parser(
        "debug",
        help="Debug apps and capture media",
        description="Logcat by app PID, screenshots, screen recordings, input, deep links, foreground activity.",
    )
    sub = parser.add_subparsers(dest="debug_action", metavar="<action>")
    sub.required = True

    p = sub.add_parser(
        "logcat", help="Stream logcat filtered by an app's PID"
    )
    p.add_argument("package", nargs="?", help="Package name (fuzzy-picked if omitted)")
    p.set_defaults(handler=_logcat)

    p = sub.add_parser("screenshot", help="Take a screenshot and save it locally")
    p.add_argument("file", nargs="?", help="Output PNG path (default: screenshot-<time>.png)")
    p.set_defaults(handler=_screenshot)

    p = sub.add_parser("record", help="Record the screen and save it locally")
    p.add_argument("file", nargs="?", help="Output MP4 path (default: recording-<time>.mp4)")
    p.add_argument(
        "--seconds", type=int, default=10,
        help="Recording length in seconds, 1-180 (default: 10)",
    )
    p.set_defaults(handler=_record)

    p = sub.add_parser("text", help="Send text input to the device")
    p.add_argument("text", nargs="+", help="Text to type")
    p.set_defaults(handler=_text)

    p = sub.add_parser("open", help="Open a deep link / URL on the device")
    p.add_argument("url", help="URL or deep link, e.g. https://example.com or myapp://home")
    p.set_defaults(handler=_open)

    p = sub.add_parser("activity", help="Show the current foreground activity")
    p.set_defaults(handler=_activity)


def _timestamp():
    return time.strftime("%Y%m%d-%H%M%S")


def _logcat(ctx, args):
    serial = ctx.resolve_device()
    package = args.package or _pick_package(ctx, serial)
    output = ctx.adb.shell("pidof", package, serial=serial, check=False).stdout
    pid = parse_pid(output)
    if not pid:
        raise AdbError(
            "{} is not running.".format(package),
            hint="Start the app first, then run logcat again.",
        )
    if ctx.dry_run:
        ctx.adb.run(
            builders.build_logcat_pid(pid), serial=serial,
            capture=False, check=False,
        )
        ctx.out("Dry run: logcat not started.")
        return 0
    ctx.out("Showing logcat for {} (PID {}). Press Ctrl+C to stop.".format(package, pid))
    ctx.adb.run(
        builders.build_logcat_pid(pid), serial=serial, capture=False, check=False
    )
    return 0


def _screenshot(ctx, args):
    serial = ctx.resolve_device()
    path = args.file or "screenshot-{}.png".format(_timestamp())
    if ctx.dry_run:
        ctx.adb.run(builders.build_screencap(), serial=serial, binary=True)
        ctx.out("Dry run: screenshot not written.")
        return 0
    result = ctx.adb.run(builders.build_screencap(), serial=serial, binary=True)
    data = result.stdout
    if isinstance(data, str):
        data = data.encode("latin-1")
    if not data:
        raise AdbError("Screenshot is empty.")
    try:
        with open(path, "wb") as handle:
            handle.write(data)
    except OSError as exc:
        raise UsageError("Cannot write {}: {}".format(path, exc))
    ctx.out("Saved screenshot: {}".format(os.path.abspath(path)))
    return 0


def _record(ctx, args):
    if args.seconds < 1 or args.seconds > 180:
        raise UsageError("--seconds must be between 1 and 180.")
    serial = ctx.resolve_device()
    path = args.file or "recording-{}.mp4".format(_timestamp())
    remote = "/sdcard/adb-fzf-screenrecord.mp4"
    if ctx.dry_run:
        ctx.adb.run(
            builders.build_screenrecord(remote, args.seconds),
            serial=serial,
        )
        ctx.adb.run(builders.build_pull(remote, path), serial=serial)
        ctx.adb.shell("rm", "-f", remote, serial=serial, check=False)
        ctx.out("Dry run: recording not created.")
        return 0
    result = ctx.adb.run(
        builders.build_screenrecord(remote, args.seconds),
        serial=serial, check=False,
    )
    if result.returncode != 0:
        detail = str(result.stderr or result.stdout or "").strip()
        raise AdbError("Screen recording failed.", hint=detail or None)
    try:
        ctx.adb.run(builders.build_pull(remote, path), serial=serial)
    finally:
        ctx.adb.shell("rm", "-f", remote, serial=serial, check=False)
    ctx.out("Saved recording: {}".format(os.path.abspath(path)))
    return 0


def _text(ctx, args):
    serial = ctx.resolve_device()
    text = " ".join(args.text)
    ctx.adb.run(builders.build_input_text(text), serial=serial)
    ctx.out("Sent text: {}".format(text))
    return 0


def _open(ctx, args):
    serial = ctx.resolve_device()
    result = ctx.adb.run(builders.build_deeplink(args.url), serial=serial, check=False)
    text = "{}{}".format(result.stdout or "", result.stderr or "").strip()
    if result.returncode != 0 or "Error" in text:
        raise AdbError(
            "Could not open {}.".format(args.url),
            hint=text or "Check that the link has a valid scheme.",
        )
    ctx.out("Opened: {}".format(args.url))
    return 0


def _activity(ctx, args):
    serial = ctx.resolve_device()
    if ctx.dry_run:
        ctx.adb.run(builders.build_foreground_activity(), serial=serial)
        ctx.out("Dry run: foreground activity not queried.")
        return 0
    output = ctx.adb.run(builders.build_foreground_activity(), serial=serial).stdout
    activity = parse_foreground_activity(output)
    if not activity:
        output = ctx.adb.run(builders.build_foreground_window(), serial=serial).stdout
        activity = parse_foreground_activity(output)
    if not activity:
        raise AdbError("Could not detect the foreground activity.")
    ctx.out(activity)
    return 0
