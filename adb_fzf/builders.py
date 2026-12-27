"""Pure command builders for adb and device shell commands.

Every function returns a list of strings (the arguments after the adb
binary) and has no side effects, so the builders are easy to test.
Host-side adb commands start with "connect", "install", "push", etc.
On-device commands start with "shell".
"""

BUILT = "shell"

# Global settings used by the animation toggle.
ANIMATION_SETTINGS = (
    "window_animation_scale",
    "transition_animation_scale",
    "animator_duration_scale",
)

# Transaction code used to refresh the screen after changing debug.layout.
LAYOUT_REFRESH_SERVICE = "activity"
LAYOUT_REFRESH_CODE = "1599295570"


# --------------------------------------------------------------------------
# Device management
# --------------------------------------------------------------------------

def wireless_target(host, port=5555):
    """Return host:port. Keep an explicit port in host unchanged."""
    host = host.strip()
    if ":" in host:
        return host
    return "{}:{}".format(host, port)


def build_connect(target):
    return ["connect", target]


def build_disconnect(target=None):
    args = ["disconnect"]
    if target:
        args.append(target)
    return args


def build_usb():
    return ["usb"]


def build_tcpip(port=5555):
    return ["tcpip", str(port)]


def build_getprop(name=None):
    if name:
        return ["shell", "getprop", name]
    return ["shell", "getprop"]


def build_wm_size():
    return ["shell", "wm", "size"]


def build_ip_addr():
    return ["shell", "ip", "-f", "inet", "addr", "show", "wlan0"]


def build_ip_route():
    return ["shell", "ip", "route"]


# --------------------------------------------------------------------------
# App lifecycle
# --------------------------------------------------------------------------

def build_pm_list(scope="all"):
    """List packages. scope is 'all', 'user' (third-party) or 'system'."""
    args = ["shell", "pm", "list", "packages"]
    if scope == "user":
        args.append("-3")
    elif scope == "system":
        args.append("-s")
    elif scope != "all":
        raise ValueError("unknown package scope: {}".format(scope))
    return args


def build_install(apk, reinstall=True):
    args = ["install"]
    if reinstall:
        args.append("-r")
    args.append(apk)
    return args


def build_uninstall(package):
    return ["uninstall", package]


def build_clear(package):
    return ["shell", "pm", "clear", package]


def build_force_stop(package):
    return ["shell", "am", "force-stop", package]


def build_launch(package):
    return [
        "shell", "monkey",
        "-p", package,
        "-c", "android.intent.category.LAUNCHER",
        "1",
    ]


def build_grant(package, permission):
    return ["shell", "pm", "grant", package, permission]


def build_revoke(package, permission):
    return ["shell", "pm", "revoke", package, permission]


def build_runtime_permissions_dumpsys(package):
    return ["shell", "dumpsys", "package", package]


def build_pm_path(package):
    return ["shell", "pm", "path", package]


# --------------------------------------------------------------------------
# Debugging and media
# --------------------------------------------------------------------------

def build_pidof(package):
    return ["shell", "pidof", package]


def build_logcat_pid(pid, extra=None):
    args = ["logcat", "--pid={}".format(pid)]
    if extra:
        args.extend(extra)
    return args


def build_screencap():
    return ["exec-out", "screencap", "-p"]


def build_screenrecord(remote_path, seconds=10):
    return [
        "shell", "screenrecord",
        "--time-limit", str(seconds),
        remote_path,
    ]


DEFAULT_MIRROR_BIT_RATE = "16m"


def build_screenrecord_stream(bit_rate=DEFAULT_MIRROR_BIT_RATE):
    """Stream the screen as raw H.264 on stdout for live mirroring."""
    return [
        "exec-out", "screenrecord",
        "--bit-rate={}".format(bit_rate),
        "--output-format=h264",
        "-",
    ]


# Characters that need a backslash for the device shell.
_SHELL_SPECIAL = set("\\\"'`$&|;<>()*?[]{}~!#")


def escape_input_text(text):
    """Escape text for `adb shell input text`.

    Spaces become %s (the input command convention). Shell special
    characters are backslash-escaped.
    """
    out = []
    for ch in text:
        if ch == " ":
            out.append("%s")
        elif ch in _SHELL_SPECIAL:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def build_input_text(text):
    return ["shell", "input", "text", escape_input_text(text)]


def build_deeplink(url):
    return [
        "shell", "am", "start",
        "-a", "android.intent.action.VIEW",
        "-d", url,
    ]


def build_foreground_activity():
    return ["shell", "dumpsys", "activity", "activities"]


def build_foreground_window():
    return ["shell", "dumpsys", "window"]


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------

def build_push(local, remote):
    return ["push", local, remote]


def build_pull(remote, local=None):
    args = ["pull", remote]
    if local:
        args.append(local)
    return args


# --------------------------------------------------------------------------
# Utility toggles
# --------------------------------------------------------------------------

def build_layout_bounds(enable):
    value = "true" if enable else "false"
    return [
        ["shell", "setprop", "debug.layout", value],
        ["shell", "service", "call", LAYOUT_REFRESH_SERVICE, LAYOUT_REFRESH_CODE],
    ]


def build_animations(enable):
    value = "1" if enable else "0"
    return [
        ["shell", "settings", "put", "global", key, value]
        for key in ANIMATION_SETTINGS
    ]


def build_wifi(enable):
    return ["shell", "svc", "wifi", "enable" if enable else "disable"]


def build_airplane(enable):
    return [
        "shell", "cmd", "connectivity", "airplane-mode",
        "enable" if enable else "disable",
    ]


_DARK_MODE_VALUES = {"on": "yes", "off": "no", "auto": "auto"}


def build_dark_mode(mode):
    if mode not in _DARK_MODE_VALUES:
        raise ValueError("unknown dark mode: {}".format(mode))
    return ["shell", "cmd", "uimode", "night", _DARK_MODE_VALUES[mode]]


def build_uimode_get():
    return ["shell", "cmd", "uimode", "night"]


def build_setting_get(key):
    return ["shell", "settings", "get", "global", key]
