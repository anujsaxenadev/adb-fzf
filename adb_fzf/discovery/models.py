"""Typed models for discovered ADB capabilities.

These models are the contract between discovery, the interactive UI and
command construction. They contain no I/O, so they are cheap to test.
"""

import time

# Bump this when the persisted shape or parser semantics change. Old cache
# files with a different schema are ignored, never trusted.
SCHEMA_VERSION = 2


def _clean(value):
    return value if value is not None else ""


class Option:
    """One command option discovered from help output."""

    __slots__ = (
        "names", "description", "takes_value", "value_name",
        "value_optional", "choices", "origin", "repeatable",
        "exclusion_group", "allow_custom",
    )

    def __init__(self, names, description="", takes_value=False,
                 value_name="", value_optional=False, choices=(),
                 origin="synopsis", repeatable=False, exclusion_group="",
                 allow_custom=False):
        self.names = tuple(names)
        self.description = description or ""
        self.takes_value = bool(takes_value)
        self.value_name = value_name or ""
        self.value_optional = bool(value_optional)
        self.choices = tuple(choices)
        self.origin = origin
        self.repeatable = bool(repeatable)
        self.exclusion_group = exclusion_group or ""
        self.allow_custom = bool(allow_custom)

    @property
    def name(self):
        return self.names[0]

    @property
    def key(self):
        """Stable identity of the option for merging and lookups."""
        for candidate in self.names:
            if candidate.startswith("--"):
                return candidate
        return self.names[0]

    @property
    def is_boolean(self):
        return not self.takes_value

    def label(self):
        flags = ", ".join(self.names)
        if self.takes_value:
            value_label = self.value_name or "VALUE"
            if self.value_optional:
                value_label = "[{}]".format(value_label)
            flags = "{} {}".format(flags, value_label)
        if self.description:
            return "{}  {}".format(flags, self.description)
        return flags

    def with_description(self, description, takes_value=None,
                         value_name=None, choices=None, repeatable=None,
                         allow_custom=None):
        return Option(
            self.names,
            description=description or self.description,
            takes_value=self.takes_value if takes_value is None else takes_value,
            value_name=self.value_name if value_name is None else value_name,
            value_optional=self.value_optional,
            choices=self.choices if choices is None else choices,
            origin=self.origin,
            repeatable=self.repeatable if repeatable is None else repeatable,
            exclusion_group=self.exclusion_group,
            allow_custom=(
                self.allow_custom if allow_custom is None else allow_custom
            ),
        )

    def to_dict(self):
        return {
            "names": list(self.names),
            "description": self.description,
            "takes_value": self.takes_value,
            "value_name": self.value_name,
            "value_optional": self.value_optional,
            "choices": list(self.choices),
            "origin": self.origin,
            "repeatable": self.repeatable,
            "exclusion_group": self.exclusion_group,
            "allow_custom": self.allow_custom,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            names=tuple(data.get("names") or ()),
            description=data.get("description", ""),
            takes_value=data.get("takes_value", False),
            value_name=data.get("value_name", ""),
            value_optional=data.get("value_optional", False),
            choices=tuple(data.get("choices") or ()),
            origin=data.get("origin", "synopsis"),
            repeatable=data.get("repeatable", False),
            exclusion_group=data.get("exclusion_group", ""),
            allow_custom=data.get("allow_custom", False),
        )

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Option({!r})".format(self.label())


class Positional:
    """One positional argument discovered from a synopsis."""

    __slots__ = ("name", "required", "multiple", "choices", "description")

    def __init__(self, name, required=True, multiple=False, choices=(),
                 description=""):
        self.name = name
        self.required = bool(required)
        self.multiple = bool(multiple)
        self.choices = tuple(choices)
        self.description = description or ""

    def label(self):
        suffix = "..." if self.multiple else ""
        prefix = "" if self.required else "[optional] "
        return "{}{}{}".format(prefix, self.name, suffix)

    def to_dict(self):
        return {
            "name": self.name,
            "required": self.required,
            "multiple": self.multiple,
            "choices": list(self.choices),
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            name=data.get("name", "ARG"),
            required=data.get("required", True),
            multiple=data.get("multiple", False),
            choices=tuple(data.get("choices") or ()),
            description=data.get("description", ""),
        )

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Positional({!r})".format(self.label())


class CommandMetadata:
    """Everything discovered about one ADB command or subcommand."""

    __slots__ = (
        "name", "description", "synopsis", "options", "positionals",
        "children", "source", "group", "notes", "help_available",
        "complex", "variants",
    )

    def __init__(self, name, description="", synopsis="", options=None,
                 positionals=None, children=None, source="adb-help",
                 group="", notes=None, help_available=False, complex=False,
                 variants=None):
        self.name = name
        self.description = description or ""
        self.synopsis = synopsis or ""
        self.options = list(options or ())
        self.positionals = list(positionals or ())
        self.children = list(children or ())
        self.source = source
        self.group = group or ""
        self.notes = list(notes or ())
        self.help_available = bool(help_available)
        self.complex = bool(complex)
        self.variants = list(variants or ())

    @property
    def requires_value_options(self):
        return [option for option in self.options if option.takes_value]

    @property
    def has_options(self):
        return bool(self.options)

    def option(self, name):
        for option in self.options:
            if name in option.names:
                return option
        return None

    def label(self):
        text = self.name
        for positional in self.positionals:
            text += " " + (
                "<{}>".format(positional.name) if positional.required
                else "[{}]".format(positional.name)
            )
        if self.description:
            text += " - " + self.description
        return text

    def status(self):
        """Human-readable discovery confidence for this command."""
        if self.source == "fallback":
            return "raw-fallback"
        if self.complex:
            return "partial"
        if self.options or self.positionals or self.children:
            return "discovered"
        return "plain"

    def classification(self):
        """Coverage category used by the inventory report."""
        if self.source == "fallback":
            return "raw fallback"
        if self.complex:
            return "partially discovered"
        if self.options or self.positionals or self.children:
            return "fully discovered"
        if self.help_available or self.description:
            return "plain command"
        return "failed"

    def to_dict(self):
        return {
            "name": self.name,
            "description": self.description,
            "synopsis": self.synopsis,
            "options": [option.to_dict() for option in self.options],
            "positionals": [pos.to_dict() for pos in self.positionals],
            "children": [child.to_dict() for child in self.children],
            "source": self.source,
            "group": self.group,
            "notes": list(self.notes),
            "help_available": self.help_available,
            "complex": self.complex,
            "variants": list(self.variants),
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            name=data.get("name", ""),
            description=data.get("description", ""),
            synopsis=data.get("synopsis", ""),
            options=[Option.from_dict(item) for item in data.get("options", [])],
            positionals=[
                Positional.from_dict(item) for item in data.get("positionals", [])
            ],
            children=[
                cls.from_dict(item) for item in data.get("children", [])
            ],
            source=data.get("source", "adb-help"),
            group=data.get("group", ""),
            notes=data.get("notes", []),
            help_available=data.get("help_available", False),
            complex=data.get("complex", False),
            variants=data.get("variants", []),
        )

    def __repr__(self):  # pragma: no cover - debugging aid
        return "CommandMetadata({!r}, {} options, {} positionals)".format(
            self.name, len(self.options), len(self.positionals)
        )


class HelpDocument:
    """Result of parsing one help text."""

    def __init__(self, commands=None, global_options=None, notes=None):
        self.commands = list(commands or ())
        self.global_options = list(global_options or ())
        self.notes = list(notes or ())


class Catalog:
    """A cached snapshot of the capability surface of one ADB binary."""

    def __init__(self, adb_path="", adb_version="", platform_tools="",
                 commands=None, global_options=None, discovered_at=None,
                 schema=SCHEMA_VERSION, notes=None):
        self.adb_path = adb_path or ""
        self.adb_version = adb_version or ""
        self.platform_tools = platform_tools or ""
        self.commands = list(commands or ())
        self.global_options = list(global_options or ())
        self.discovered_at = discovered_at or time.time()
        self.schema = schema
        self.notes = list(notes or ())

    def find(self, name):
        for command in self.commands:
            if command.name == name:
                return command
        return None

    def inventory(self):
        rows = []
        for command in self.commands:
            rows.append({
                "command": command.name,
                "group": command.group,
                "status": command.status(),
                "classification": command.classification(),
                "help_available": command.help_available,
                "options": len(command.options),
                "positionals": len(command.positionals),
                "children": len(command.children),
                "source": command.source,
            })
        return rows

    def option_count(self):
        return sum(len(command.options) for command in self.commands)

    def classifications(self):
        counts = {}
        for command in self.commands:
            label = command.classification()
            counts[label] = counts.get(label, 0) + 1
        return counts

    def to_dict(self):
        return {
            "schema": self.schema,
            "adb_path": self.adb_path,
            "adb_version": self.adb_version,
            "platform_tools": self.platform_tools,
            "discovered_at": self.discovered_at,
            "notes": list(self.notes),
            "global_options": [item.to_dict() for item in self.global_options],
            "commands": [item.to_dict() for item in self.commands],
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            adb_path=data.get("adb_path", ""),
            adb_version=data.get("adb_version", ""),
            platform_tools=data.get("platform_tools", ""),
            commands=[
                CommandMetadata.from_dict(item)
                for item in data.get("commands", [])
            ],
            global_options=[
                Option.from_dict(item) for item in data.get("global_options", [])
            ],
            discovered_at=data.get("discovered_at"),
            schema=data.get("schema", SCHEMA_VERSION),
            notes=data.get("notes", []),
        )
