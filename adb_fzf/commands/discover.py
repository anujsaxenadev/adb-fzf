"""Inspect the discovery catalog.

These commands make the discovery result visible: what ADB exposes, how
much of each command could be parsed, and where the cache lives.
"""

import argparse
import json
import os
import time

from ..discovery.cache import DiscoveryCache
from ..discovery.models import SCHEMA_VERSION
from ..errors import UsageError


def register(subparsers):
    parser = subparsers.add_parser(
        "discover",
        help="Show ADB commands discovered from the installed binary",
        description=(
            "Inspect the capability catalog: commands, parsed options, "
            "positional arguments and discovery confidence."
        ),
    )
    sub = parser.add_subparsers(dest="discover_action", metavar="<action>")
    sub.required = True

    p = sub.add_parser("list", help="List discovered ADB commands")
    p.add_argument("--json", action="store_true", help="Print JSON")
    p.set_defaults(handler=_list)

    p = sub.add_parser("show", help="Show the metadata of one command")
    p.add_argument("name", help="ADB command name, e.g. install")
    p.set_defaults(handler=_show)

    p = sub.add_parser(
        "probe", help="Probe command-specific help for one command"
    )
    p.add_argument("name", help="ADB command name, e.g. logcat")
    p.add_argument(
        "--allow-risky", action="store_true",
        help="Permit probing a command classified as destructive",
    )
    p.set_defaults(handler=_probe)

    p = sub.add_parser(
        "inventory", help="Report discovery coverage for every command"
    )
    p.add_argument("--json", action="store_true", help="Print JSON")
    p.set_defaults(handler=_inventory)

    p = sub.add_parser("refresh", help="Ignore the cache and discover again")
    p.set_defaults(handler=_refresh)

    p = sub.add_parser("cache", help="Show cache location and status")
    p.set_defaults(handler=_cache)


def _list(ctx, args):
    catalog = ctx.catalog()
    if args.json:
        ctx.out(json.dumps(catalog.to_dict(), indent=2))
        return 0
    for command in catalog.commands:
        ctx.out("{:<24} {:<14} {}".format(
            command.name, command.status(), command.description
        ))
    return 0


def _emit_command(ctx, command):
    ctx.out("command: {}".format(command.name))
    ctx.out("group: {}".format(command.group or "-"))
    ctx.out("status: {}".format(command.status()))
    ctx.out("classification: {}".format(command.classification()))
    ctx.out("source: {}".format(command.source))
    ctx.out("help available: {}".format(
        "yes" if command.help_available else "no"
    ))
    ctx.out("synopsis: {}".format(command.synopsis))
    ctx.out("description: {}".format(command.description or "-"))
    if command.variants:
        ctx.out("variants:")
        for variant in command.variants:
            ctx.out("  {}".format(variant))
    if command.options:
        ctx.out("options:")
        for option in command.options:
            ctx.out("  {}".format(option.label()))
    if command.positionals:
        ctx.out("positional arguments:")
        for positional in command.positionals:
            ctx.out("  {}".format(positional.label()))
    if command.children:
        ctx.out("children:")
        for child in command.children:
            ctx.out("  {}".format(child.label()))
    if command.notes:
        ctx.out("notes:")
        for note in command.notes:
            ctx.out("  {}".format(note))


def _show(ctx, args):
    catalog = ctx.catalog()
    command = catalog.find(args.name)
    if command is None:
        raise UsageError("Unknown command: {}".format(args.name))
    _emit_command(ctx, command)
    return 0


def _probe(ctx, args):
    catalog = ctx.catalog()
    command = catalog.find(args.name)
    if command is None:
        raise UsageError("Unknown command: {}".format(args.name))
    enrich = getattr(ctx.discovery, "enrich_command", None)
    if enrich is not None:
        command = enrich(
            command, allow_risky=args.allow_risky, force=True
        )
    _emit_command(ctx, command)
    return 0


def _inventory(ctx, args):
    catalog = ctx.catalog()
    rows = catalog.inventory()
    if args.json:
        ctx.out(json.dumps({
            "adb_version": catalog.adb_version,
            "platform_tools": catalog.platform_tools,
            "schema": catalog.schema,
            "commands": len(rows),
            "options": catalog.option_count(),
            "classifications": catalog.classifications(),
            "rows": rows,
        }, indent=2))
        return 0
    for row in rows:
        ctx.out(
            "{:<24} {:<14} {:<22} options={:<3} positionals={:<3} {} {}".format(
                row["command"], row["status"], row["classification"],
                row["options"], row["positionals"],
                "help" if row["help_available"] else "",
                row["source"],
            ).rstrip()
        )
    ctx.out("")
    ctx.out("commands: {}".format(len(rows)))
    ctx.out("options: {}".format(catalog.option_count()))
    for label, count in sorted(catalog.classifications().items()):
        ctx.out("{}: {}".format(label, count))
    return 0


def _refresh(ctx, args):
    catalog = ctx.catalog(refresh=True)
    ctx.out("Rediscovered {} commands from adb {}.".format(
        len(catalog.commands), catalog.adb_version
    ))
    ctx.out("Cache: {}".format(DiscoveryCache().path))
    return 0


def _cache(ctx, args):
    cache = DiscoveryCache()
    catalog = ctx.catalog()
    path = cache.path
    ctx.out("path: {}".format(path))
    if os.path.exists(path):
        age = max(0, int(time.time() - os.path.getmtime(path)))
        ctx.out("updated: {} seconds ago".format(age))
    else:
        ctx.out("updated: not written")
    ctx.out("schema: {}".format(SCHEMA_VERSION))
    ctx.out("adb: {} ({})".format(catalog.adb_version, catalog.adb_path))
    ctx.out("platform tools: {}".format(catalog.platform_tools or "unknown"))
    ctx.out("commands: {}".format(len(catalog.commands)))
    ctx.out("options: {}".format(catalog.option_count()))
    return 0
