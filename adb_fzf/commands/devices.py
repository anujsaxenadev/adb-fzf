"""Device management commands."""

from .. import builders
from ..errors import AdbError
from ..parsers.device_info import (
    build_device_info,
    parse_getprop,
    parse_ip_address,
    parse_wm_size,
)
from ..parsers.devices import format_devices


def register(subparsers):
    parser = subparsers.add_parser(
        "device",
        help="Manage devices and emulators",
        description="List, pick, connect, and inspect Android devices.",
    )
    sub = parser.add_subparsers(dest="device_action", metavar="<action>")
    sub.required = True

    p = sub.add_parser("list", help="List connected devices")
    p.set_defaults(handler=_list)

    p = sub.add_parser("pick", help="Fuzzy-pick the active device")
    p.set_defaults(handler=_pick)

    p = sub.add_parser("use", help="Set the active device by serial")
    p.add_argument("serial", help="Device serial, e.g. emulator-5554")
    p.set_defaults(handler=_use)

    p = sub.add_parser(
        "info",
        help="Show device specs (OS, API level, IP, resolution)",
    )
    p.set_defaults(handler=_info)

    p = sub.add_parser(
        "connect",
        help="Connect to a device over Wi-Fi (adb connect)",
    )
    p.add_argument("host", help="Device IP or IP:PORT")
    p.add_argument(
        "--port", type=int, default=5555,
        help="TCP port when HOST has no port (default: 5555)",
    )
    p.set_defaults(handler=_connect)

    p = sub.add_parser("disconnect", help="Disconnect a wireless device")
    p.add_argument(
        "target", nargs="?",
        help="IP:PORT to disconnect (default: all wireless devices)",
    )
    p.set_defaults(handler=_disconnect)

    p = sub.add_parser(
        "mode",
        help="Switch a device between USB and TCP modes",
        description="Use `usb` for USB mode, or `tcp [PORT]` to enable adb over TCP.",
    )
    p.add_argument("mode", choices=["usb", "tcp"], help="Target mode")
    p.add_argument(
        "port", nargs="?", type=int, default=5555,
        help="TCP port for tcp mode (default: 5555)",
    )
    p.set_defaults(handler=_mode)


def _list(ctx, args):
    devices = ctx.adb.devices()
    if not devices:
        ctx.out("No devices connected.")
        return 0
    active = ctx.state.get_active_device()
    for device in devices:
        marker = "* " if device.serial == active else "  "
        ctx.out("{}{} ({})".format(marker, device.serial, device.state))
    return 0


def _pick(ctx, args):
    devices = ctx.adb.devices()
    if ctx.dry_run:
        ctx.out("Dry run: active device not changed.")
        return 0
    if not devices:
        raise AdbError(
            "No devices connected.",
            hint="Connect a device with USB, or run: adb-fzf device connect HOST",
        )
    selection = ctx.ui.pick(format_devices(devices), prompt="Select device")
    serial = selection.split()[0]
    ctx.state.set_active_device(serial)
    ctx.out("Active device: {}".format(selection))
    return 0


def _use(ctx, args):
    if ctx.dry_run:
        ctx.out("Dry run: would set active device to {}.".format(args.serial))
        return 0
    ctx.state.set_active_device(args.serial)
    ctx.out("Active device: {}".format(args.serial))
    return 0


def _device_ip(adb, serial):
    output = adb.run(builders.build_ip_addr(), serial=serial).stdout
    ip = parse_ip_address(output)
    if ip:
        return ip
    try:
        output = adb.run(builders.build_ip_route(), serial=serial).stdout
    except AdbError:
        return None
    return parse_ip_address(output)


def _info(ctx, args):
    serial = ctx.resolve_device()
    props_text = ctx.adb.run(builders.build_getprop(), serial=serial).stdout
    size_text = ctx.adb.run(builders.build_wm_size(), serial=serial).stdout
    ip = _device_ip(ctx.adb, serial)
    info = build_device_info(
        parse_getprop(props_text),
        size=parse_wm_size(size_text),
        ip=ip,
        serial=serial,
    )
    for label, value in info.items():
        ctx.out("{}: {}".format(label, value if value else "Unknown"))
    return 0


def _connect(ctx, args):
    target = builders.wireless_target(args.host, args.port)
    result = ctx.adb.run(builders.build_connect(target), check=False)
    text = "{}{}".format(result.stdout or "", result.stderr or "").strip()
    lowered = text.lower()
    if "connected to" not in lowered and "already connected" not in lowered:
        raise AdbError(
            "Could not connect to {}.".format(target),
            hint=text or "Check the IP, port, and that wireless debugging is enabled.",
        )
    ctx.out(text)
    return 0


def _disconnect(ctx, args):
    result = ctx.adb.run(builders.build_disconnect(args.target), check=False)
    text = "{}{}".format(result.stdout or "", result.stderr or "").strip()
    if "error" in text.lower():
        raise AdbError(
            "Could not disconnect{}.".format(
                " " + args.target if args.target else ""
            ),
            hint=text,
        )
    ctx.out(text or "Disconnected.")
    return 0


def _mode(ctx, args):
    serial = ctx.resolve_device()
    if not ctx.confirm_destructive(
        "switch {} to {} mode".format(serial, args.mode.upper())
    ):
        ctx.out("Cancelled.")
        return 1
    if args.mode == "usb":
        ctx.adb.run(builders.build_usb(), serial=serial)
        ctx.out("Switched {} to USB mode.".format(serial))
        return 0
    ctx.adb.run(builders.build_tcpip(args.port), serial=serial)
    ip = _device_ip(ctx.adb, serial)
    if ip:
        ctx.out("Switched {} to TCP mode.".format(serial))
        ctx.out("Connect with: adb-fzf device connect {} --port {}".format(ip, args.port))
    else:
        ctx.out("Switched {} to TCP mode on port {}.".format(serial, args.port))
        ctx.out("Connect with: adb-fzf device connect <device-ip> --port {}".format(args.port))
    return 0
