"""Command modules. Each module registers its own subcommands."""

from . import apps, debug, devices, files, mirror, raw, utils

MODULES = (devices, apps, debug, files, utils, mirror, raw)


def register_all(subparsers):
    for module in MODULES:
        module.register(subparsers)
