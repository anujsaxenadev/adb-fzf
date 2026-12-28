"""CLI layer: argument parsing, wiring, error reporting."""

import argparse
import os
import sys

from . import __version__
from .adapters.adb import AdbClient, DryRunAdb
from .adapters.clipboard import Clipboard
from .adapters.fzf import FzfUI, NonInteractiveUI, TextUI
from .commands import register_all
from .context import AppContext
from .discovery.cache import DiscoveryCache
from .discovery.source import AdbCapabilityDiscovery
from .errors import AdbFzfError, SelectionCancelled
from .menu import Menu, choose_numbered
from .state import StateStore

EPILOG = """\
run `adb-fzf` with no arguments to open the interactive command menu.
the menu lists the adb-fzf workflows and every command that the installed
adb reports.
use --no-fzf (or a non-terminal stdin) to print this help instead.

examples:
  adb-fzf                         open the interactive command menu
  adb-fzf explore                 search every discovered ADB command
  adb-fzf explore install         configure and run `adb install`
  adb-fzf install app.apk         run any discovered ADB command directly
  adb-fzf shell getprop ro.product.model
  adb-fzf explore shell           pick a device tool and subcommand
  adb-fzf explore shell pm clear  run a complete command directly
  adb-fzf discover inventory      show discovery coverage
  adb-fzf discover probe logcat   probe command-specific help
  adb-fzf --dry-run explore uninstall com.example.app
  adb-fzf device pick             fuzzy-pick the active device
  adb-fzf device info             show OS, API level, IP, resolution
  adb-fzf app list --user         list third-party packages
  adb-fzf mirror                  mirror the screen live with ffplay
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
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print exact adb argument arrays and do not run or write anything",
    )
    parser.add_argument(
        "-y", "--yes", dest="assume_yes", action="store_true",
        help="Skip the confirmation prompt for destructive commands",
    )
    parser.add_argument(
        "--refresh-discovery", action="store_true",
        help="Ignore the discovery cache and read the ADB help again",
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


def _build_context(adb, ui, args):
    discovery = AdbCapabilityDiscovery(
        executable=adb.executable, cache=DiscoveryCache()
    )
    ctx = AppContext(
        adb=adb,
        ui=ui,
        state=StateStore(),
        clipboard=Clipboard(),
        discovery=discovery,
        refresh_discovery=getattr(args, "refresh_discovery", False),
        dry_run=getattr(args, "dry_run", False),
        assume_yes=getattr(args, "assume_yes", False),
    )
    ctx.device_override = args.device or os.environ.get("ANDROID_SERIAL")
    return ctx


def _execute(args):
    adb = AdbClient()
    if getattr(args, "needs_adb", True):
        try:
            adb.ensure_available()
        except AdbFzfError as error:
            _report_error(error)
            return error.exit_code

    interactive = not args.no_fzf and sys.stdin.isatty()
    if interactive:
        ui = FzfUI()
        if not ui.available():
            ui = TextUI()
    else:
        ui = NonInteractiveUI()
    ctx = _build_context(adb, ui, args)
    if getattr(args, "dry_run", False):
        ctx.adb = DryRunAdb(adb, out=ctx.out)

    try:
        exit_code = args.handler(ctx, args) or 0
        if (args.copy and exit_code == 0
                and not getattr(args, "dry_run", False)):
            ctx.copy_output()
            ctx.out("Copied output to clipboard.")
        return exit_code
    except AdbFzfError as error:
        _report_error(error)
        return error.exit_code
    except KeyboardInterrupt:
        print("", file=sys.stderr)
        return 130


def _catalog_commands(adb, args):
    """Best-effort discovery for the default menu. Never fatal."""
    try:
        discovery = AdbCapabilityDiscovery(
            executable=adb.executable, cache=DiscoveryCache()
        )
        return discovery.catalog(
            refresh=getattr(args, "refresh_discovery", False)
        ).commands
    except (AdbFzfError, OSError):
        return []


def _adb_entry_label(command):
    return "adb {} - {}".format(command.name, command.description).rstrip(" -")


def _run_adb_command(name, args):
    namespace = argparse.Namespace(
        tokens=[name],
        interactive=True,
        nested=False,
        handler=None,
        device=args.device,
        copy=False,
        no_fzf=False,
        dry_run=getattr(args, "dry_run", False),
        assume_yes=getattr(args, "assume_yes", False),
        refresh_discovery=getattr(args, "refresh_discovery", False),
    )
    from .commands import explore

    namespace.handler = explore._explore
    return _execute(namespace)


def _run_default_menu(parser, args):
    if args.no_fzf or not sys.stdin.isatty():
        parser.print_help()
        return 0

    adb = AdbClient()
    try:
        adb.ensure_available()
        available = True
    except AdbFzfError:
        available = False
    adb_commands = _catalog_commands(adb, args) if available else []

    menu = Menu(parser)
    labels = [group.label for group in menu.groups]
    labels.extend(_adb_entry_label(command) for command in adb_commands)

    ui = FzfUI()
    try:
        if ui.available():
            selected = ui.pick(
                labels,
                prompt="Select command",
                header="adb-fzf workflows and discovered ADB commands",
            )
        else:
            print("fzf not found. Falling back to a numbered menu.")
            selected = choose_numbered(
                labels, labels, "Choose a command", input, print
            )
    except SelectionCancelled:
        return 0
    if not selected:
        return 0

    for command, label in zip(adb_commands, labels[len(menu.groups):]):
        if label == selected:
            return _run_adb_command(command.name, args)

    group = next(
        (item for item, label in zip(menu.groups, labels) if label == selected),
        None,
    )
    if group is None:
        return 0
    if ui.available():
        tokens = _collect_group(menu, group, ui)
    else:
        tokens = _collect_group_numbered(menu, group)
    if not tokens:
        return 0
    try:
        selected_args = parser.parse_args(tokens)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    if getattr(selected_args, "handler", None) is None:
        parser.print_help()
        return 0
    selected_args.device = args.device
    selected_args.copy = args.copy
    selected_args.no_fzf = args.no_fzf
    selected_args.dry_run = getattr(args, "dry_run", False)
    selected_args.assume_yes = getattr(args, "assume_yes", False)
    selected_args.refresh_discovery = getattr(args, "refresh_discovery", False)
    return _execute(selected_args)


def _collect_group_numbered(menu, group):
    """Numbered prompt fallback for a workflow group."""
    if len(group.actions) == 1 and group.actions[0].group is None:
        action = group.actions[0]
    else:
        action = choose_numbered(
            group.actions,
            [item.label for item in group.actions],
            "Select an action",
            input,
            print,
        )
        if action is None:
            return None

    def pick_choice(spec):
        choices = list(spec.choices)
        return choose_numbered(
            choices, choices, "Select {}".format(spec.metavar), input, print
        )

    return menu._collect(action, pick_choice, input)


def _collect_group(menu, group, ui):
    """Prompt for a workflow action and its arguments."""
    if len(group.actions) == 1 and group.actions[0].group is None:
        action = group.actions[0]
    else:
        try:
            selected = ui.pick(
                [item.label for item in group.actions],
                prompt="Select action",
                header=group.label,
            )
        except SelectionCancelled:
            return None
        action = next(
            (item for item in group.actions if item.label == selected), None
        )
        if action is None:
            return None
    return menu._collect(
        action,
        pick_choice=lambda spec: ui.pick(list(spec.choices), prompt=spec.metavar),
        input_fn=input,
    )


def _workflow_names(parser):
    import argparse

    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def _expand_top_level_adb(argv, parser):
    """Route a discovered ADB command used as adb-fzf <command>.

    Existing adb-fzf workflows keep precedence. A token that matches a
    command reported by the installed ADB is rewritten to `explore`, so
    new Platform Tools commands work without a code change. Unknown
    tokens are left for argparse to report as an invalid choice.
    """
    workflows = _workflow_names(parser)
    index = 0
    while index < len(argv):
        token = argv[index]
        if token in ("-d", "--device"):
            index += 2
            continue
        if token.startswith("--device="):
            index += 1
            continue
        if token in ("--no-fzf", "--copy", "--dry-run", "-y", "--yes",
                     "--refresh-discovery"):
            index += 1
            continue
        break
    if index >= len(argv):
        return None
    token = argv[index]
    if token.startswith("-") or token in workflows:
        return None
    adb = AdbClient()
    try:
        adb.ensure_available()
        discovery = AdbCapabilityDiscovery(
            executable=adb.executable, cache=DiscoveryCache()
        )
        names = {command.name for command in discovery.catalog().commands}
    except (AdbFzfError, OSError):
        return None
    if token not in names:
        return None
    return argv[:index] + ["explore"] + argv[index:]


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
        expanded = _expand_top_level_adb(argv, parser)
        args = parser.parse_args(expanded if expanded is not None else argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        return _run_default_menu(parser, args)
    return _execute(args)
