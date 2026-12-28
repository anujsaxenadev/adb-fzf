"""Discovery-driven command frontend.

``adb-fzf explore`` lists every command the installed ADB reports and
builds an interactive form from the parsed metadata. The command is
generic: nothing here lists ADB commands by hand. When the arguments are
already complete, the command runs without any prompt.

Nested device commands are discovered through the device itself. Host
commands without usable options run directly. Unknown commands fall back
to raw ADB passthrough with their arguments unchanged.
"""

import argparse
import shlex
import sys

from ..discovery.adapters import ValueResolver
from ..discovery.builder import CommandBuilder
from ..discovery.device import DeviceDiscovery
from ..discovery.models import CommandMetadata
from ..discovery.prompt import Prompter
from ..discovery.safety import (
    assess,
    format_array,
    format_command,
)
from ..errors import AdbError, SelectionCancelled, UsageError
from ..parsers.packages import parse_packages

# Commands that talk to the ADB server or the host, so they must not get -s.
HOST_WIDE = {
    "devices", "connect", "disconnect", "pair", "mdns", "start-server",
    "kill-server", "version", "help", "keygen", "attach", "detach",
}

DEVICE_OPTION = "(run with arguments)"
TYPE_COMMAND = "(type a command)"


def register(subparsers):
    parser = subparsers.add_parser(
        "explore",
        help="Explore and run any command the installed ADB exposes",
        description=(
            "Discover ADB commands from the installed binary, configure "
            "options interactively, then run the command. With arguments "
            "the command runs directly; add -i before the command to force "
            "the interactive form."
        ),
    )
    parser.add_argument(
        "tokens", nargs=argparse.REMAINDER, metavar="COMMAND",
        help="ADB command and arguments, e.g. install -r app.apk",
    )
    parser.add_argument(
        "-i", "--interactive", action="store_true",
        help="Open the interactive form even when arguments are given",
    )
    parser.add_argument(
        "--nested", action="store_true",
        help="For `shell`, discover device-side tools and subcommands",
    )
    parser.set_defaults(handler=_explore)


def _needs_arguments(command):
    """True when a command cannot run without user-provided values."""
    if any(positional.required for positional in command.positionals):
        return True
    return any(
        option.takes_value and not option.value_optional
        for option in command.options
    )


def _explore(ctx, args):
    tokens = list(args.tokens)
    if tokens and tokens[0] == "--":
        tokens = tokens[1:]
    catalog = ctx.catalog()
    command = None
    if tokens and not args.interactive:
        candidate = catalog.find(tokens[0])
        if candidate is None:
            return execute(
                ctx, tokens, dry_run=ctx.dry_run,
                assume_yes=ctx.assume_yes, auto_device=False,
            )
        shell_interactive = (
            candidate.name == "shell"
            and len(tokens) == 1
            and (args.nested or ctx.ui.available())
        )
        incomplete = len(tokens) == 1 and _needs_arguments(candidate)
        if not shell_interactive and not incomplete:
            return execute(
                ctx, tokens, dry_run=ctx.dry_run, assume_yes=ctx.assume_yes
            )
        command = candidate

    if not tokens and command is None:
        if not catalog.commands:
            raise AdbError(
                "No ADB commands discovered.",
                hint="Run `adb-fzf discover refresh` and check `adb --help`.",
            )
        labels = [command.label() for command in catalog.commands]
        selected = ctx.ui.pick(
            labels, prompt="Search ADB commands",
            header="Commands from {}".format(catalog.adb_version),
        )
        command = next(
            (item for item, label in zip(catalog.commands, labels)
             if label == selected),
            None,
        )
        if command is None:
            raise AdbError("Command not found: {}".format(selected))
    elif command is None:
        name = tokens[0]
        command = catalog.find(name)
        if command is None:
            # Unknown to the discovered help: never block it. Pass the
            # command through to adb exactly as supplied.
            return execute(
                ctx, tokens, dry_run=ctx.dry_run,
                assume_yes=ctx.assume_yes, auto_device=False,
            )

    if command.name == "shell" and (
        args.nested or ctx.ui.available() or args.interactive
    ):
        initial = tokens[1:] if tokens else []
        argv = _configure_shell(ctx, command, initial=initial)
        if argv is not None:
            return execute(
                ctx, argv, dry_run=ctx.dry_run, assume_yes=ctx.assume_yes
            )

    command = ctx.enrich(command)
    if (command.complex and not command.options and not command.positionals
            and ctx.ui.available()):
        prefill = tokens[1:] if tokens else []
        if prefill:
            argv = [command.name] + prefill
        else:
            text = _ask_line(
                "Arguments for {} (empty to run alone): ".format(command.name)
            )
            argv = [command.name] + _split_shell_words(text or "")
        return execute(
            ctx, argv, dry_run=ctx.dry_run, assume_yes=ctx.assume_yes
        )
    resolver = _resolver(ctx, command)
    argv = Prompter(ctx.ui, resolver, out=ctx.out).configure(command)
    return execute(
        ctx, argv, dry_run=ctx.dry_run, assume_yes=ctx.assume_yes
    )


def _resolver(ctx, command):
    serial = [None]

    def device_serial():
        if serial[0] is None:
            serial[0] = ctx.resolve_device()
        return serial[0]

    def packages():
        output = ctx.adb.run(
            ["shell", "pm", "list", "packages", "-3"], serial=device_serial()
        ).stdout
        names = parse_packages(output)
        if not names:
            output = ctx.adb.run(
                ["shell", "pm", "list", "packages"], serial=device_serial()
            ).stdout
            names = parse_packages(output)
        return names

    def devices():
        return [device.serial for device in ctx.adb.devices()]

    def abis():
        output = ctx.adb.run(
            ["shell", "getprop", "ro.product.cpu.abilist"],
            serial=device_serial(), check=False,
        ).stdout
        return [item.strip() for item in (output or "").split(",") if item.strip()]

    device_side = command.source == "device-help"
    command_name = command.name
    if device_side:
        command_name = "shell {}".format(command.name)
    return ValueResolver(
        ui=ctx.ui, out=ctx.out, packages=packages, devices=devices,
        abis=abis, command_name=command_name, device_side=device_side,
    )


def _ask_line(prompt, ask=None):
    try:
        return (ask or input)(prompt)
    except EOFError:
        raise SelectionCancelled()


def _split_shell_words(text):
    try:
        return shlex.split(text)
    except ValueError as exc:
        raise UsageError("Invalid shell command arguments: {}".format(exc))


def _configure_shell(ctx, command, initial=None):
    """Pick device-side tools and subcommands, then configure the leaf."""
    serial = ctx.resolve_device()
    discovery = DeviceDiscovery(ctx.adb.executable, serial=serial)
    initial = [str(token) for token in (initial or [])]
    chain = []
    remaining = []

    if initial:
        chain.append(initial[0])
        remaining = initial[1:]
    else:
        tools = discovery.shell_tools()
        if not tools:
            return None
        tool = ctx.ui.pick(
            tools + [TYPE_COMMAND],
            prompt="Select device tool",
            header="Tools in /system/bin on {}".format(serial),
        )
        if tool == TYPE_COMMAND:
            text = _ask_line("shell command: ")
            if not text.strip():
                raise UsageError("A shell command is required.")
            return ["shell"] + _split_shell_words(text)
        chain.append(tool)

    last_metadata = None
    ask_args = False
    for _ in range(6):
        children = discovery.children(chain)
        if not children:
            break
        names = {child.name: child for child in children}
        next_child = None
        if remaining:
            if remaining[0] in names:
                next_child = names[remaining.pop(0)]
            else:
                # The remaining tokens are arguments for the current node.
                break
        else:
            labels = [
                child.label() if child.description else child.name
                for child in children
            ]
            labels.append(DEVICE_OPTION)
            selected = ctx.ui.pick(
                labels,
                prompt="Select {} subcommand".format(" ".join(chain)),
                header="Discovered on {}".format(serial),
            )
            if selected == DEVICE_OPTION:
                ask_args = True
                break
            next_child = next(
                (child for child, label in zip(children, labels)
                 if label == selected),
                None,
            )
            if next_child is None:
                raise SelectionCancelled()
        chain.append(next_child.name)
        last_metadata = next_child

    if remaining:
        return ["shell"] + chain + remaining

    if last_metadata is not None:
        resolver = _resolver(ctx, last_metadata)
        return Prompter(ctx.ui, resolver, out=ctx.out).configure(
            last_metadata, base=["shell"] + chain[:-1]
        )

    if ask_args or not initial:
        text = _ask_line(
            "{} arguments (empty to run alone): ".format(chain[-1])
        )
        return ["shell"] + chain + _split_shell_words(text)
    return ["shell"] + chain


def execute(ctx, argv, dry_run=False, assume_yes=False, ask=input,
            auto_device=True):
    """Run an ADB argument array with risk checks and exit-code propagation."""
    argv = [str(item) for item in argv if str(item) != ""]
    if not argv:
        raise UsageError("No ADB command given.")
    risk = assess(argv)
    serial = None
    if auto_device and needs_device(argv):
        if dry_run:
            try:
                serial = ctx.resolve_device()
            except AdbError:
                serial = None
        else:
            serial = ctx.resolve_device()
    elif getattr(ctx, "device_override", None) and needs_device(argv):
        serial = ctx.device_override

    ctx.out("Command: {}".format(format_command(argv, serial)))
    if risk.destructive:
        ctx.out("Warning: this command {}.".format(risk.reason))
    if dry_run:
        ctx.out("Argument array: {}".format(format_array(argv, serial)))
        ctx.out("Dry run: command not executed.")
        return 0
    if risk.destructive and not assume_yes:
        interactive = False
        try:
            interactive = bool(ctx.ui.available())
        except Exception:
            interactive = False
        if not interactive and sys.stdin.isatty():
            interactive = True
        if not interactive:
            raise UsageError(
                "This command {} and needs confirmation.".format(risk.reason),
                hint="Pass --yes to run it in a non-interactive script.",
            )
        try:
            answer = ask("Run it? [y/N] ")
        except EOFError:
            answer = ""
        if (answer or "").strip().lower() not in ("y", "yes"):
            ctx.out("Cancelled.")
            return 1
    result = ctx.adb.run(argv, serial=serial, capture=False, check=False)
    return result.returncode


def needs_device(argv):
    head = str(argv[0]).split(":")[0]
    if head.startswith("wait-for"):
        return False
    return head not in HOST_WIDE
