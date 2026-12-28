"""Raw adb passthrough with automatic device selection.

This preserves the original adb-fzf.sh behavior: when several devices
are connected and no -s flag is present, fuzzy-pick a device first.
"""

import argparse

from ..discovery.safety import format_array, format_command
from ..parsers.devices import format_devices


def register(subparsers):
    parser = subparsers.add_parser(
        "raw",
        help="Run a raw adb command with device picking (legacy behavior)",
        description="Run any adb command. Picks a device with fzf when several are connected.",
    )
    parser.add_argument(
        "adb_args", nargs=argparse.REMAINDER,
        metavar="ADB_ARGS", help="Arguments passed to adb",
    )
    parser.set_defaults(handler=_raw)


def _raw(ctx, args):
    adb_args = list(args.adb_args)
    if not adb_args:
        ctx.adb.run([], capture=False)
        return 0
    if ctx.dry_run:
        ctx.out("Command: {}".format(format_command(adb_args)))
        ctx.out("Argument array: {}".format(format_array(adb_args)))
        ctx.out("Dry run: command not executed.")
        return 0
    if "-s" in adb_args:
        result = ctx.adb.run(adb_args, capture=False, check=False)
        return result.returncode

    devices = ctx.adb.devices()
    serial = None
    if len(devices) > 1:
        selection = ctx.ui.pick(format_devices(devices), prompt="Select device")
        serial = selection.split()[0]
        ctx.out("Selected Device : {}\n".format(selection))
    result = ctx.adb.run(adb_args, serial=serial, capture=False, check=False)
    return result.returncode
