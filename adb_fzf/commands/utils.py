"""Utility toggles and clipboard commands."""

from .. import builders
from ..errors import UsageError


def register(subparsers):
    parser = subparsers.add_parser(
        "util",
        help="Toggles and small utilities",
        description="Layout bounds, animations, Wi-Fi, airplane mode, dark mode, clipboard.",
    )
    sub = parser.add_subparsers(dest="util_action", metavar="<action>")
    sub.required = True

    p = sub.add_parser("layout-bounds", help="Toggle layout bounds overlay")
    p.add_argument("state", choices=["on", "off", "toggle"])
    p.set_defaults(handler=_layout_bounds)

    p = sub.add_parser("animations", help="Toggle system animations")
    p.add_argument("state", choices=["on", "off", "toggle"])
    p.set_defaults(handler=_animations)

    p = sub.add_parser("wifi", help="Turn Wi-Fi on or off")
    p.add_argument("state", choices=["on", "off", "toggle"])
    p.set_defaults(handler=_wifi)

    p = sub.add_parser("airplane", help="Turn airplane mode on or off")
    p.add_argument("state", choices=["on", "off", "toggle"])
    p.set_defaults(handler=_airplane)

    p = sub.add_parser("dark-mode", help="Set dark mode (night mode)")
    p.add_argument("state", choices=["on", "off", "auto", "toggle"])
    p.set_defaults(handler=_dark_mode)

    p = sub.add_parser("copy", help="Copy text to the computer clipboard")
    p.add_argument("text", nargs="+", help="Text to copy")
    p.set_defaults(handler=_copy, needs_adb=False)


def _is_on(value):
    return value.strip() in ("1", "true", "yes", "on")


def _toggle_wanted(ctx, state, current_on):
    if state == "on":
        return True
    if state == "off":
        return False
    return not current_on


def _layout_bounds(ctx, args):
    serial = ctx.resolve_device()
    if not ctx.confirm_destructive("change the layout bounds setting"):
        ctx.out("Cancelled.")
        return 1
    current = _is_on(
        ctx.adb.run(builders.build_getprop("debug.layout"), serial=serial).stdout
    )
    enable = _toggle_wanted(ctx, args.state, current)
    for command in builders.build_layout_bounds(enable):
        ctx.adb.run(command, serial=serial)
    ctx.out("Layout bounds: {}".format("on" if enable else "off"))
    return 0


def _animations(ctx, args):
    serial = ctx.resolve_device()
    if not ctx.confirm_destructive("change system animation settings"):
        ctx.out("Cancelled.")
        return 1
    names = builders.ANIMATION_SETTINGS
    values = [
        ctx.adb.run(builders.build_setting_get(name), serial=serial).stdout.strip()
        for name in names
    ]
    current_on = any(not value.startswith("0") for value in values)
    enable = _toggle_wanted(ctx, args.state, current_on)
    for command in builders.build_animations(enable):
        ctx.adb.run(command, serial=serial)
    ctx.out("Animations: {}".format("on" if enable else "off"))
    return 0


def _wifi(ctx, args):
    serial = ctx.resolve_device()
    if not ctx.confirm_destructive("change the Wi-Fi state"):
        ctx.out("Cancelled.")
        return 1
    current = _is_on(
        ctx.adb.run(builders.build_setting_get("wifi_on"), serial=serial).stdout
    )
    enable = _toggle_wanted(ctx, args.state, current)
    ctx.adb.run(builders.build_wifi(enable), serial=serial)
    ctx.out("Wi-Fi: {}".format("on" if enable else "off"))
    return 0


def _airplane(ctx, args):
    serial = ctx.resolve_device()
    if not ctx.confirm_destructive("change airplane mode"):
        ctx.out("Cancelled.")
        return 1
    current = _is_on(
        ctx.adb.run(builders.build_setting_get("airplane_mode_on"), serial=serial).stdout
    )
    enable = _toggle_wanted(ctx, args.state, current)
    ctx.adb.run(builders.build_airplane(enable), serial=serial)
    ctx.out("Airplane mode: {}".format("on" if enable else "off"))
    return 0


def _dark_mode(ctx, args):
    if not ctx.confirm_destructive("change the dark mode setting"):
        ctx.out("Cancelled.")
        return 1
    serial = ctx.resolve_device()
    mode = args.state
    if mode == "toggle":
        output = ctx.adb.run(builders.build_uimode_get(), serial=serial).stdout.lower()
        if "night mode: no" in output:
            mode = "on"
        elif "night mode: yes" in output:
            mode = "off"
        else:
            mode = "on"
    ctx.adb.run(builders.build_dark_mode(mode), serial=serial)
    ctx.out("Dark mode: {}".format(mode))
    return 0


def _copy(ctx, args):
    text = " ".join(args.text)
    if ctx.dry_run:
        ctx.out("Dry run: clipboard not changed.")
        return 0
    if ctx.clipboard is None:
        raise UsageError("Clipboard is not configured.")
    ctx.clipboard.copy(text)
    ctx.out("Copied to clipboard.")
    return 0
