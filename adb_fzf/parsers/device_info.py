"""Parsers for device specs: properties, screen size, and IP address."""

import re

_GETPROP_RE = re.compile(r"^\[([^\]]+)\]: \[(.*)\]$")
_SIZE_RE = re.compile(r"(Physical|Override) size:\s*(\d+)x(\d+)")
_IPV4 = r"(\d{1,3}(?:\.\d{1,3}){3})"
_INET_RE = re.compile(r"\binet\s+" + _IPV4)
_SRC_RE = re.compile(r"\bsrc\s+" + _IPV4)


def parse_getprop(output):
    """Parse `getprop` output into a {key: value} dict."""
    props = {}
    for raw in output.splitlines():
        match = _GETPROP_RE.match(raw.strip())
        if match:
            props[match.group(1)] = match.group(2)
    return props


def parse_wm_size(output):
    """Parse `wm size` output. Return (width, height) or None.

    An override size takes priority over the physical size.
    """
    physical = None
    override = None
    for line in output.splitlines():
        match = _SIZE_RE.search(line)
        if not match:
            continue
        size = (int(match.group(2)), int(match.group(3)))
        if match.group(1) == "Override":
            override = size
        else:
            physical = size
    return override or physical


def parse_ip_address(output):
    """Extract an IPv4 address from `ip addr` or `ip route` output."""
    for line in output.splitlines():
        match = _INET_RE.search(line)
        if match:
            return match.group(1)
    match = _SRC_RE.search(output)
    if match:
        return match.group(1)
    return None


def build_device_info(props, size=None, ip=None, serial=None):
    """Assemble a display-ready ordered spec dict."""
    resolution = "{}x{}".format(size[0], size[1]) if size else None
    return {
        "Serial": serial or props.get("ro.serialno"),
        "Model": props.get("ro.product.model"),
        "Manufacturer": props.get("ro.product.manufacturer"),
        "Android version": props.get("ro.build.version.release"),
        "API level": props.get("ro.build.version.sdk"),
        "Resolution": resolution,
        "IP address": ip,
    }
