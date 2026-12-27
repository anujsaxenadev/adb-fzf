"""CLI layer: argument parsing, wiring, error reporting."""

import argparse
import os
import sys

from . import __version__
from .adapters.adb import AdbClient
from .adapters.clipboard import Clipboard
from .adapters.fzf import FzfUI, NonInteractiveUI
from .commands import register_all
from .context import AppContext
from .errors import AdbFzfError, SelectionCancelled
from .menu import Menu
from .state import StateStore

EPILOG = """\
run `adb-fzf` with no arguments to open the interactive command menu.
use --no-fzf (or a non-terminal stdin) to print this help instead.

examples:
  adb-fzf                         open the interactive command menu
  adb-fzf device pick              fuzzy-pick the active device
  adb-fzf device info              show OS, API level, IP, resolution
  adb-fzf device connect 192.168.1.20
  adb-fzf app list --user          list third-party packages
  adb-fzf app clear com.example.app
  adb-fzf app pull-apk com.example.app ./apks
  adb-fzf debug logcat             pick an app, stream its logcat
  adb-fzf debug screenshot shot.png
  adb-fzf mirror                   mirror the screen live with ffplay
  adb-fzf util dark-mode toggle
  adb-fzf raw shell getprop ro.product.model
"""


def build_parser():
    parser = argparse.ArgumentParser(
        prog="adb-fzf",
        description=(
            "Interactive all-in-one ADB helper with fuzzy finding.\n"
            "Run without arguments to open the command menu."
        ),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version",
        version="adb-fzf {}".format(__version__),
    )
    parser.add_argument(
        "-d", "--device", metavar="SERIAL",
        help="Target device serial (skips the device picker)",
    )
    parser.add_argument(
        "--no-fzf", action="store_true",
        help="Disable interactive pickers; values must be passed as arguments",
    )
    parser.add_argument(
        "--copy", action="store_true",
        help="Copy the command output to the clipboard",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    register_all(subparsers)
    return parser


def _report_error(error):
    print(error.format(), file=sys.stderr)


def _split_raw_args(argv):
    """Split argv at the `raw` token so adb flags like -s are not parsed."""
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "raw":
            return argv[: i + 1], argv[i + 1:]
        if token in ("-d", "--device"):
            i += 2
            continue
        if token.startswith("-"):
            i += 1
            continue
        return None
    return None


def _execute(args):
    adb = AdbClient()
    if getattr(args, "needs_adb", True):
        try:
            adb.ensure_available()
        except AdbFzfError as error:
            _report_error(error)
            return error.exit_code

    interactive = not args.no_fzf and sys.stdin.isatty()
    ui = FzfUI() if interactive else NonInteractiveUI()
    ctx = AppContext(
        adb=adb,
        ui=ui,
        state=StateStore(),
        clipboard=Clipboard(),
    )
    ctx.device_override = args.device or os.environ.get("ANDROID_SERIAL")

    try:
        exit_code = args.handler(ctx, args) or 0
        if args.copy and exit_code == 0:
            ctx.copy_output()
            ctx.out("Copied output to clipboard.")
        return exit_code
    except AdbFzfError as error:
        _report_error(error)
        return error.exit_code
    except KeyboardInterrupt:
        print("", file=sys.stderr)
        return 130


def _run_default_menu(parser, args):
    if args.no_fzf or not sys.stdin.isatty():
        parser.print_help()
        return 0

    menu = Menu(parser)
    ui = FzfUI()
    try:
        if ui.available():
            tokens = menu.run_fzf(ui)
        else:
            print("fzf not found. Falling back to a numbered menu.")
            tokens = menu.run_numbered()
    except SelectionCancelled:
        return 0
    if not tokens:
        return 0
    try:
        selected = parser.parse_args(tokens)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    if getattr(selected, "handler", None) is None:
        parser.print_help()
        return 0
    selected.device = args.device
    selected.copy = args.copy
    selected.no_fzf = args.no_fzf
    return _execute(selected)


def main(argv=None):
    parser = build_parser()
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    split = _split_raw_args(argv)
    raw_args = None
    if split is not None:
        head, raw_args = split
        args = parser.parse_args(head)
        if raw_args:
            args.adb_args = raw_args
    else:
        args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        return _run_default_menu(parser, args)
    return _execute(args)
