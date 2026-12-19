"""Parsers for package lists, APK paths, and runtime permissions."""

import re
from typing import List, NamedTuple


class Permission(NamedTuple):
    name: str
    granted: bool


def parse_packages(output):
    """Parse `pm list packages` output into package names."""
    packages = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("package:"):
            line = line[len("package:"):].strip()
        if line:
            packages.append(line)
    return packages


def parse_package_paths(output):
    """Parse `pm path <package>` output into APK paths."""
    paths = []
    for raw in output.splitlines():
        line = raw.strip()
        if line.startswith("package:"):
            path = line[len("package:"):].strip()
            if path:
                paths.append(path)
    return paths


_PERMISSION_RE = re.compile(r"^([\w.]+): granted=(true|false)")


def parse_runtime_permissions(output):
    """Parse runtime permissions from `dumpsys package <package>`.

    Only entries under the "runtime permissions:" section are returned.
    """
    permissions = []
    in_section = False
    base_indent = 0
    for line in output.splitlines():
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if stripped == "runtime permissions:":
            in_section = True
            base_indent = indent
            continue
        if not in_section:
            continue
        if not stripped:
            continue
        if indent <= base_indent:
            break
        match = _PERMISSION_RE.match(stripped)
        if match:
            permissions.append(
                Permission(match.group(1), match.group(2) == "true")
            )
    return permissions
