"""App lifecycle commands."""

import os

from .. import builders
from ..errors import AdbError, UsageError
from ..parsers.packages import (
    parse_package_paths,
    parse_packages,
    parse_runtime_permissions,
)


def register(subparsers):
    parser = subparsers.add_parser(
        "app",
        help="Manage installed apps",
        description="Search, install, remove, and control Android apps.",
    )
    sub = parser.add_subparsers(dest="app_action", metavar="<action>")
    sub.required = True

    p = sub.add_parser("list", help="List installed packages")
    _add_scope(p)
    p.set_defaults(handler=_list)

    p = sub.add_parser("pick", help="Fuzzy-pick an installed package")
    _add_scope(p)
    p.set_defaults(handler=_pick)

    p = sub.add_parser("install", help="Install one or more APK files")
    p.add_argument("apks", nargs="+", metavar="APK", help="APK file path")
    p.add_argument(
        "--no-reinstall", action="store_true",
        help="Do not pass -r (fail if the app is already installed)",
    )
    p.set_defaults(handler=_install)

    p = sub.add_parser("uninstall", help="Uninstall a package")
    _add_package(p, required=False)
    p.set_defaults(handler=_uninstall)

    p = sub.add_parser(
        "clear", help="Clear app data and cache (pm clear)"
    )
    _add_package(p, required=False)
    p.set_defaults(handler=_clear)

    p = sub.add_parser("force-stop", help="Force-stop a package")
    _add_package(p, required=False)
    p.set_defaults(handler=_force_stop)

    p = sub.add_parser("restart", help="Force-stop then launch a package")
    _add_package(p, required=False)
    p.set_defaults(handler=_restart)

    p = sub.add_parser("grant", help="Grant a runtime permission")
    _add_package(p, required=False)
    p.add_argument("permission", nargs="?", help="Permission name, e.g. android.permission.CAMERA")
    p.set_defaults(handler=_grant)

    p = sub.add_parser("revoke", help="Revoke a runtime permission")
    _add_package(p, required=False)
    p.add_argument("permission", nargs="?", help="Permission name, e.g. android.permission.CAMERA")
    p.set_defaults(handler=_revoke)

    p = sub.add_parser("permissions", help="Show runtime permissions of a package")
    _add_package(p, required=False)
    p.set_defaults(handler=_permissions)

    p = sub.add_parser("pull-apk", help="Pull installed APK file(s) to this computer")
    _add_package(p, required=False)
    p.add_argument(
        "dest", nargs="?", default=".",
        help="Destination directory (default: current directory)",
    )
    p.set_defaults(handler=_pull_apk)


def _add_scope(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--user", dest="scope", action="store_const", const="user",
        help="Only third-party (user) packages",
    )
    group.add_argument(
        "--system", dest="scope", action="store_const", const="system",
        help="Only system packages",
    )
    parser.set_defaults(scope="all")


def _add_package(parser, required):
    parser.add_argument(
        "package", nargs=None if required else "?",
        help="Package name (fuzzy-picked if omitted)",
    )


def _list_packages(ctx, serial, scope):
    output = ctx.adb.run(builders.build_pm_list(scope), serial=serial).stdout
    return parse_packages(output)


def _pick_package(ctx, serial, scope="all"):
    packages = _list_packages(ctx, serial, scope)
    if not packages:
        raise AdbError("No installed packages found.")
    return ctx.ui.pick(packages, prompt="Select package").strip()


def _resolve_package(ctx, serial, package):
    if package:
        return package
    return _pick_package(ctx, serial)


def _runtime_permissions(ctx, serial, package):
    output = ctx.adb.run(
        builders.build_runtime_permissions_dumpsys(package), serial=serial
    ).stdout
    return parse_runtime_permissions(output)


def _expect_success(result, action, target):
    text = "{}{}".format(result.stdout or "", result.stderr or "").strip()
    if result.returncode != 0 or "Success" not in text:
        raise AdbError(
            "Failed to {} {}.".format(action, target),
            hint=text or None,
        )
    return text


def _list(ctx, args):
    serial = ctx.resolve_device()
    packages = _list_packages(ctx, serial, args.scope)
    if not packages:
        ctx.out("No packages found.")
        return 0
    for package in packages:
        ctx.out(package)
    return 0


def _pick(ctx, args):
    serial = ctx.resolve_device()
    ctx.out(_pick_package(ctx, serial, args.scope))
    return 0


def _install(ctx, args):
    serial = ctx.resolve_device()
    for apk in args.apks:
        if not os.path.isfile(apk):
            raise UsageError("APK file not found: {}".format(apk))
        command = builders.build_install(apk, reinstall=not args.no_reinstall)
        result = ctx.adb.run(command, serial=serial, check=False)
        text = _expect_success(result, "install", apk)
        ctx.out(text)
    return 0


def _uninstall(ctx, args):
    serial = ctx.resolve_device()
    package = _resolve_package(ctx, serial, args.package)
    if not ctx.confirm_destructive(
        "uninstall {} and remove its data".format(package)
    ):
        ctx.out("Cancelled.")
        return 1
    result = ctx.adb.run(builders.build_uninstall(package), serial=serial, check=False)
    ctx.out(_expect_success(result, "uninstall", package))
    return 0


def _clear(ctx, args):
    serial = ctx.resolve_device()
    package = _resolve_package(ctx, serial, args.package)
    if not ctx.confirm_destructive(
        "clear all data for {}".format(package)
    ):
        ctx.out("Cancelled.")
        return 1
    result = ctx.adb.run(builders.build_clear(package), serial=serial, check=False)
    ctx.out(_expect_success(result, "clear data for", package))
    return 0


def _force_stop(ctx, args):
    serial = ctx.resolve_device()
    package = _resolve_package(ctx, serial, args.package)
    ctx.adb.run(builders.build_force_stop(package), serial=serial)
    ctx.out("Force-stopped {}".format(package))
    return 0


def _restart(ctx, args):
    serial = ctx.resolve_device()
    package = _resolve_package(ctx, serial, args.package)
    ctx.adb.run(builders.build_force_stop(package), serial=serial)
    ctx.adb.run(builders.build_launch(package), serial=serial)
    ctx.out("Restarted {}".format(package))
    return 0


def _pick_permission(ctx, serial, package):
    permissions = _runtime_permissions(ctx, serial, package)
    if not permissions:
        raise AdbError(
            "No runtime permissions found for {}.".format(package),
            hint="Pass the permission name explicitly, e.g. android.permission.CAMERA",
        )
    names = [p.name for p in permissions]
    return ctx.ui.pick(names, prompt="Select permission").strip()


def _grant_or_revoke(ctx, args, grant):
    serial = ctx.resolve_device()
    package = _resolve_package(ctx, serial, args.package)
    permission = args.permission or _pick_permission(ctx, serial, package)
    if grant:
        command = builders.build_grant(package, permission)
        action = "Granted"
    else:
        command = builders.build_revoke(package, permission)
        action = "Revoked"
    ctx.adb.run(command, serial=serial)
    ctx.out("{} {} for {}".format(action, permission, package))
    return 0


def _grant(ctx, args):
    return _grant_or_revoke(ctx, args, grant=True)


def _revoke(ctx, args):
    return _grant_or_revoke(ctx, args, grant=False)


def _permissions(ctx, args):
    serial = ctx.resolve_device()
    package = _resolve_package(ctx, serial, args.package)
    permissions = _runtime_permissions(ctx, serial, package)
    if not permissions:
        ctx.out("No runtime permissions found for {}.".format(package))
        return 0
    for perm in permissions:
        state = "granted" if perm.granted else "denied"
        ctx.out("{} ({})".format(perm.name, state))
    return 0


def _pull_apk(ctx, args):
    serial = ctx.resolve_device()
    package = _resolve_package(ctx, serial, args.package)
    output = ctx.adb.run(builders.build_pm_path(package), serial=serial).stdout
    paths = parse_package_paths(output)
    if not paths:
        raise AdbError(
            "Could not find APK path for {}.".format(package),
            hint="The package may be uninstalled or not readable.",
        )
    if not ctx.dry_run:
        try:
            os.makedirs(args.dest, exist_ok=True)
        except OSError as exc:
            raise UsageError("Cannot create destination {}: {}".format(args.dest, exc))
    for remote in paths:
        local = os.path.join(args.dest, "{}-{}".format(package, os.path.basename(remote)))
        if ctx.dry_run:
            ctx.adb.run(builders.build_pull(remote, local), serial=serial)
            ctx.out("Dry run: would pull {} -> {}".format(remote, local))
        else:
            ctx.adb.run(builders.build_pull(remote, local), serial=serial)
            ctx.out("Pulled {} -> {}".format(remote, local))
    return 0
