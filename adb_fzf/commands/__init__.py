"""Command modules. Each module registers its own subcommands."""

from . import apps, debug, devices, files, raw, utils

MODULES = (devices, apps, debug, files, utils, raw)


def register_all(subparsers):
    for module in MODULES:
        module.register(subparsers)
