"""ADB capability discovery.

This module answers one question: what can the installed ADB binary do?
It runs the binary, parses help text, and caches the result. Process
execution is injected, so tests can feed real help output without ADB.

Discovery is deliberately conservative:

* ``adb --help`` is the primary source. It needs no device and gives the
  full command surface, grouped by category.
* ``adb <command> --help`` is tried lazily and only for commands that
  cannot change device state. Many ADB versions answer with a device
  error, so a failure is normal and not an error condition.
"""

import hashlib
import os
import re
import subprocess
import time
from typing import NamedTuple

from .cache import DiscoveryCache
from .models import Catalog, SCHEMA_VERSION
from .parser import parse_adb_help, parse_generic_help
from .safety import is_safe_to_probe

_VERSION = re.compile(r"Android Debug Bridge version ([^\s]+)")
_PLATFORM = re.compile(r"^Version\s+(\S+)$", re.MULTILINE)
_INSTALLED = re.compile(r"^Installed as (.+)$", re.MULTILINE)


class HelpResult(NamedTuple):
    code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


class SubprocessHelpRunner:
    """Runs an executable with a hard timeout.

    Help output is untrusted: some commands wait for a device and never
    return. A timeout is therefore part of normal operation, not a bug.
    """

    def __init__(self, executable, timeout=4.0, env=None):
        self.executable = executable
        self.timeout = timeout
        self.env = env

    def run(self, args, timeout=None):
        limit = self.timeout if timeout is None else timeout
        cmd = [self.executable] + [str(item) for item in args]
        try:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                timeout=limit,
                env=self.env,
            )
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout or ""
            err = exc.stderr or ""
            if isinstance(out, bytes):
                out = out.decode("utf-8", "replace")
            if isinstance(err, bytes):
                err = err.decode("utf-8", "replace")
            return HelpResult(124, out, err, True)
        except FileNotFoundError:
            return HelpResult(127, "", "executable not found", False)
        except OSError as exc:
            return HelpResult(126, "", str(exc), False)
        return HelpResult(proc.returncode, proc.stdout or "", proc.stderr or "")


class AdbVersion(NamedTuple):
    version: str = ""
    platform_tools: str = ""
    installed_as: str = ""
    raw: str = ""

    @property
    def label(self):
        parts = [part for part in (self.version, self.platform_tools) if part]
        return " ".join(parts) or "unknown"


def parse_version_output(text):
    """Parse ``adb version`` output."""
    text = text or ""
    version = _VERSION.search(text)
    platform = _PLATFORM.search(text)
    installed = _INSTALLED.search(text)
    return AdbVersion(
        version=version.group(1) if version else "",
        platform_tools=platform.group(1) if platform else "",
        installed_as=installed.group(1).strip() if installed else "",
        raw=text.strip(),
    )


def cache_key(executable, version, schema=SCHEMA_VERSION):
    """Identity of an ADB install: path, binary stat, and versions."""
    parts = [schema, os.path.realpath(executable)]
    try:
        stat = os.stat(executable)
        parts.extend([str(stat.st_size), str(stat.st_mtime_ns)])
    except OSError:
        parts.append("missing")
    parts.extend([version.version, version.platform_tools])
    digest = hashlib.sha256("|".join(str(part) for part in parts).encode())
    return digest.hexdigest()[:32]


class AdbCapabilityDiscovery:
    def __init__(self, executable="adb", runner=None, cache=None,
                 timeout=4.0, clock=time.time, command_help_timeout=2.0):
        self.executable = executable
        self._runner = runner or SubprocessHelpRunner(executable, timeout=timeout)
        self._cache = cache if cache is not None else DiscoveryCache()
        self._clock = clock
        self._command_help_timeout = command_help_timeout
        self._version = None
        self._last_catalog = None
        self._last_key = None

    def version(self):
        if self._version is None:
            result = self._runner.run(["version"], timeout=4.0)
            self._version = parse_version_output(result.stdout or result.stderr)
        return self._version

    def top_level_help(self):
        """Return ``adb --help`` text, or ``adb help`` as a fallback."""
        for args in (["--help"], ["help"]):
            result = self._runner.run(args)
            if result.code == 0 and result.stdout.strip():
                return result.stdout
        # Some builds print help on stderr or return a non-zero code.
        for args in (["--help"], ["help"]):
            result = self._runner.run(args)
            text = (result.stdout or "") + (result.stderr or "")
            if "Android Debug Bridge" in text or "global options" in text:
                return text
        return ""

    def command_help(self, tokens, allow_risky=False):
        """Best-effort help for one command. Returns text or ``None``.

        Risky commands are skipped by default: probing them could change
        device state (``adb reboot --help`` is not safe on every version).
        """
        tokens = [str(token) for token in tokens]
        if not tokens:
            return None
        if not allow_risky and not is_safe_to_probe(tokens):
            return None
        for suffix in (["--help"], ["-h"]):
            result = self._runner.run(
                tokens + suffix, timeout=self._command_help_timeout
            )
            text = (result.stdout or "").strip()
            if result.code == 0 and text and _looks_like_help(text):
                return text
        return None

    def catalog(self, refresh=False):
        """Return the discovered catalog, from cache when possible."""
        version = self.version()
        key = cache_key(self.executable, version)
        self._last_key = key
        if not refresh:
            cached = self._cache.load(key)
            if cached is not None and cached.commands:
                self._last_catalog = cached
                return cached

        text = self.top_level_help()
        if text:
            document = parse_adb_help(text)
        else:
            document = parse_adb_help("")

        catalog = Catalog(
            adb_path=version.installed_as or self.executable,
            adb_version=version.version,
            platform_tools=version.platform_tools,
            commands=document.commands,
            global_options=document.global_options,
            discovered_at=self._clock(),
            schema=SCHEMA_VERSION,
            notes=document.notes,
        )
        if not text:
            catalog.notes.append("adb --help returned no usable text")
        if catalog.commands:
            self._cache.save(key, catalog)
        self._last_catalog = catalog
        return catalog

    def enrich_command(self, command, allow_risky=False, force=False):
        """Try ``adb <command> --help`` and merge richer metadata.

        A command-specific help probe is opportunistic. Many ADB versions
        require a device, wait for one, or reject ``--help``. A failed or
        timed-out probe leaves the top-level metadata unchanged and is
        recorded in notes so the next run does not wait again.
        """
        if command is None or command.source == "fallback":
            return command
        if not force and any(
            "command-specific help" in note for note in command.notes
        ):
            return command
        if not force and (
            command.options or command.positionals or command.children
        ):
            # The top-level help already gave structured metadata.
            return command
        text = self.command_help([command.name], allow_risky=allow_risky)
        if not text:
            command.notes.append("command-specific help unavailable")
            return command
        document = parse_generic_help(text, source="command-help")
        parsed = _pick_help_command(document, command.name)
        if parsed is None:
            command.notes.append("command-specific help text could not be parsed")
            return command
        merged = False
        for option in parsed.options:
            current = None
            for existing in command.options:
                if set(existing.names) & set(option.names):
                    current = existing
                    break
            if current is None:
                command.options.append(option)
                merged = True
            else:
                index = command.options.index(current)
                command.options[index] = current.with_description(
                    option.description or current.description,
                    takes_value=current.takes_value or option.takes_value,
                    value_name=option.value_name or current.value_name,
                    choices=option.choices or current.choices,
                    repeatable=current.repeatable or option.repeatable,
                    allow_custom=current.allow_custom or option.allow_custom,
                )
                merged = True
        existing_positionals = {pos.name for pos in command.positionals}
        for positional in parsed.positionals:
            if positional.name not in existing_positionals:
                command.positionals.append(positional)
                merged = True
        if parsed.description and not command.description:
            command.description = parsed.description
            merged = True
        if parsed.complex:
            command.complex = True
        for note in parsed.notes:
            if note not in command.notes:
                command.notes.append(note)
        if merged:
            if "command-help" not in command.source:
                command.source = "{}+command-help".format(command.source)
            command.help_available = True
            if self._last_catalog is not None and self._last_key:
                self._cache.save(self._last_key, self._last_catalog)
        else:
            command.notes.append("command-specific help had no parseable entries")
        return command

    def probe_command(self, name, allow_risky=False):
        """Return one command with command-specific help applied."""
        catalog = self.catalog()
        command = catalog.find(name)
        if command is None:
            return None
        return self.enrich_command(
            command, allow_risky=allow_risky, force=True
        )

    def refresh(self):
        """Drop the cache entry and discover again."""
        version = self.version()
        self._cache.clear()
        return self.catalog(refresh=True), cache_key(self.executable, version)


def _pick_help_command(document, name):
    if not document.commands:
        return None
    for command in document.commands:
        if command.name == name:
            return command
    for command in document.commands:
        if not command.name:
            return command
    if len(document.commands) == 1:
        return document.commands[0]
    return None


def _looks_like_help(text):
    lowered = text.lower()
    if "no devices/emulators found" in lowered:
        return False
    if "waiting for device" in lowered:
        return False
    if "error:" in lowered and "usage" not in lowered:
        return False
    return len(text.splitlines()) > 1
