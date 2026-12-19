"""File push and pull commands."""

import os

from .. import builders
from ..errors import AdbError, UsageError


def register(subparsers):
    parser = subparsers.add_parser(
        "file",
        help="Push and pull files",
        description="Copy files between this computer and the device.",
    )
    sub = parser.add_subparsers(dest="file_action", metavar="<action>")
    sub.required = True

    p = sub.add_parser("push", help="Push a local file to the device")
    p.add_argument("local", help="Local file path")
    p.add_argument(
        "remote", nargs="?",
        help="Remote path (default: /sdcard/Download/<filename>)",
    )
    p.set_defaults(handler=_push)

    p = sub.add_parser("pull", help="Pull a file from the device")
    p.add_argument("remote", help="Remote file path")
    p.add_argument(
        "local", nargs="?",
        help="Local path (default: ./<filename>)",
    )
    p.set_defaults(handler=_pull)


def _push(ctx, args):
    if not os.path.isfile(args.local):
        raise UsageError("Local file not found: {}".format(args.local))
    serial = ctx.resolve_device()
    remote = args.remote or "/sdcard/Download/{}".format(os.path.basename(args.local))
    result = ctx.adb.run(builders.build_push(args.local, remote), serial=serial, check=False)
    if result.returncode != 0:
        detail = str(result.stderr or result.stdout or "").strip()
        raise AdbError(
            "Push failed: {} -> {}".format(args.local, remote),
            hint=detail or None,
        )
    ctx.out("Pushed {} -> {}".format(args.local, remote))
    return 0


def _pull(ctx, args):
    serial = ctx.resolve_device()
    local = args.local or os.path.basename(args.remote.rstrip("/")) or "pulled-file"
    result = ctx.adb.run(builders.build_pull(args.remote, local), serial=serial, check=False)
    if result.returncode != 0:
        detail = str(result.stderr or result.stdout or "").strip()
        raise AdbError(
            "Pull failed: {} -> {}".format(args.remote, local),
            hint=detail or None,
        )
    ctx.out("Pulled {} -> {}".format(args.remote, local))
    return 0
