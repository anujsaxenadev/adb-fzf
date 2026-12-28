"""Parsers that turn ADB help text into structured metadata.

ADB help is human text, not an API. The parsers here are deliberately
tolerant: unknown lines become notes, unbalanced brackets are ignored,
and every parser can return an empty result without raising.

There are two entry points:

* ``parse_adb_help(text)`` parses the top-level ``adb --help`` output.
  It knows about grouped sections and the synopsis style used by ADB.
* ``parse_generic_help(text, source)`` parses any other help text, for
  example ``adb shell pm help``. It detects the indentation of command
  entries instead of assuming a fixed layout.
"""

import re

from .models import CommandMetadata, HelpDocument, Option, Positional

# A bracketed group like "[--instant]" or "[-z ALGORITHM]".
_TOKEN = re.compile(r"\[[^\]]*\]|\S+")

# "  -r, --replace DESC" style option descriptions. The quoted form
# ("'-k': keep ...") also appears in ADB help.
_OPTION_LINE = re.compile(
    r"^\s*(?:'(?P<quoted>-{1,2}[\w.-]+)'|(?P<plain>-{1,2}[\w.-]+))"
    r"(?:=(?P<eqvalue>\S+))?"
    r"(?:,\s*(?P<alt>-{1,2}[\w.-]+))?"
    r"(?:\s+(?P<value><[^>]+>|[A-Z][\w.|/-]*))?"
    r"\s*:\s*(?P<desc>.*)$"
)

# A body line such as "-a Dexopt all packages" that uses a single space
# instead of a colon. Only used inside a help block, never on prose.
_OPTION_SPACED = re.compile(
    r"^\s*(?P<plain>-{1,2}[A-Za-z][\w-]*)\s+(?P<desc>[A-Z].*)$"
)

# "(any/none/brotli/lz4/zstd)" -> enumerated values.
_CHOICES = re.compile(
    r"\(([a-z0-9][a-z0-9_-]*(?:[/|][a-z0-9][a-z0-9_-]*)+)\)"
)

_CLUSTER = re.compile(r"-[A-Za-z0-9]{2,}")
_VALUE_PLACEHOLDER = re.compile(r"^[A-Z][A-Z0-9_.:|/-]*$")
_SECTION_TITLES = ("global options", "environment variables")
_PLACEHOLDER_TOKEN = re.compile(r"^[A-Z][A-Z0-9_]*$")


def _indent(line):
    return len(line) - len(line.lstrip())


def _is_section_header(line):
    if not line or line[0].isspace():
        return False
    text = line.rstrip()
    return text.endswith(":") and text.count(":") == 1


def _clean_group(title):
    title = title.rstrip(":").strip()
    return re.sub(r"\s*\(.*\)\s*$", "", title).strip()


def _choices_from_text(text):
    match = _CHOICES.search(text or "")
    if not match:
        return ()
    parts = re.split(r"[/|]", match.group(1))
    return tuple(part for part in parts if part)


def _choices_from_name(value_name):
    """Extract fixed choices from a value placeholder.

    ``ALGORITHM`` stays free text. ``0/1/2`` and
    ``all|data|system`` become fixed choices. A mixed form such as
    ``USER_ID|all|current`` keeps ``all`` and ``current`` as choices and
    sets allow_custom so the user can also type a numeric id.
    """
    name = (value_name or "").strip("<>[]")
    if not re.search(r"[/|]", name):
        return (), False
    parts = [part.strip() for part in re.split(r"[/|]", name) if part.strip()]
    if len(parts) < 2:
        return (), False
    literals = []
    has_placeholder = False
    for part in parts:
        if _PLACEHOLDER_TOKEN.match(part) and not part.isdigit():
            has_placeholder = True
        else:
            literals.append(part)
    if not literals:
        return (), False
    if has_placeholder:
        return tuple(literals), True
    return tuple(literals), False


def _looks_like_value(fragment):
    word, _optional, _group, _alt, _nested = fragment
    if word.startswith("-"):
        return False
    if word.startswith("<") and word.endswith(">") and len(word) > 2:
        return True
    if re.fullmatch(r"[\d./|:+-]+", word):
        # Enumerated numeric values such as "0/1/2".
        return True
    if "|" in word:
        # Alternative values such as USER_ID|all|current or internal|UUID.
        return True
    return bool(_VALUE_PLACEHOLDER.match(word))


def _strip_placeholder(word):
    if word.startswith("<") and word.endswith(">"):
        return word[1:-1]
    return word


def _split_top_level(text, separator):
    parts = []
    current = []
    depth = 0
    for char in text:
        if char == "[":
            depth += 1
        elif char == "]":
            depth = max(0, depth - 1)
        if char == separator and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def _split_words(text):
    words = []
    current = []
    depth = 0
    for char in text:
        if char == "[":
            depth += 1
            current.append(char)
        elif char == "]":
            depth = max(0, depth - 1)
            current.append(char)
        elif char.isspace() and depth == 0:
            if current:
                words.append("".join(current))
                current = []
        else:
            current.append(char)
    if current:
        words.append("".join(current))
    return words


def _split_spaced_pipe(segment):
    parts = []
    current = []
    depth = 0
    for index, char in enumerate(segment):
        if char == "[":
            depth += 1
        elif char == "]":
            depth = max(0, depth - 1)
        if char == "|" and depth == 0:
            previous = segment[index - 1] if index > 0 else ""
            following = segment[index + 1] if index + 1 < len(segment) else ""
            if previous.isspace() and following.isspace():
                parts.append("".join(current).strip())
                current = []
                continue
        current.append(char)
    parts.append("".join(current).strip())
    return [part for part in parts if part]


def _split_alternatives(segment):
    """Split a bracket body on alternative separators.

    ADB writes option alternatives with spaces around the pipe
    (``[--cancel | --disable]``) and value alternatives without spaces
    (``[all|data|system]``). Only the former become separate fragments.
    Spaces inside nested brackets do not split.
    """
    spaced = _split_spaced_pipe(segment)
    if len(spaced) > 1:
        return spaced
    if "[" in segment or "]" in segment:
        return [segment]
    parts = _split_top_level(segment, "|")
    if len(parts) > 1 and all(
        len(part.strip()) > 1 and part.strip().startswith("-")
        for part in parts
    ):
        return parts
    return [segment]


class _SynopsisScanner:
    """Bracket-aware synopsis tokenizer.

    Returns fragments of ``(word, optional, group, alt_group, nested)``.
    ``nested`` marks a word that came from a bracket inside an already
    optional bracket, which is how an optional option value is written.
    """

    def __init__(self):
        self.fragments = []
        self._group = 0
        self._alt = 0

    def scan(self, text):
        self._scan_segment(text, optional=False, group=None, alt=None,
                           nested=False)
        return self.fragments

    def _next_group(self):
        self._group += 1
        return self._group

    def _next_alt(self):
        self._alt += 1
        return "alt{}".format(self._alt)

    def _scan_segment(self, segment, optional, group, alt, nested):
        parts = _split_alternatives(segment)
        if len(parts) > 1:
            option_parts = [
                part for part in parts
                if part.lstrip().startswith("-") and len(part.strip()) > 1
            ]
            non_option_parts = [part for part in parts if part not in option_parts]
            if option_parts:
                alt_group = self._next_alt()
                for part in option_parts:
                    self._scan_segment(part, optional, group, alt_group, nested)
                for part in non_option_parts:
                    first = part.split()[0] if part.split() else ""
                    if _VALUE_PLACEHOLDER.match(first):
                        self._scan_segment(part, optional, group, None, nested)
                return
            # A pure value alternative: keep one word so the positional
            # parser can turn it into choices.
            self.fragments.append(
                ("|".join(parts), optional, group, alt, nested)
            )
            return

        for token in _split_words(segment):
            if token.endswith("|-"):
                token = token[:-2]
            if token.startswith("[") and token.endswith("]"):
                inner = token[1:-1]
                token_group = self._next_group() if group is None else group
                inner_words = _split_words(inner)
                if (len(inner_words) > 1 and all(
                    not word.startswith("-") and "[" not in word
                    and "|" not in word
                    for word in inner_words
                )):
                    self.fragments.append((
                        " ".join(inner_words), True, token_group, alt,
                        optional or nested,
                    ))
                    continue
                self._scan_segment(
                    inner, optional=True, group=token_group, alt=alt,
                    nested=optional or nested,
                )
            elif token.startswith("["):
                token_group = self._next_group() if group is None else group
                self._scan_segment(
                    token[1:], optional=True, group=token_group, alt=alt,
                    nested=optional or nested,
                )
            elif token.endswith("]"):
                self._scan_segment(
                    token[:-1], optional=optional, group=group, alt=alt,
                    nested=nested,
                )
            elif token:
                self.fragments.append(
                    (token, optional, group, alt, nested)
                )


def parse_synopsis(synopsis, name):
    """Split a command synopsis into options and positional arguments.

    Returns ``(options, positionals, complex)``. ``complex`` is True when
    the synopsis uses syntax the parser cannot model (for example the
    ``wait-for[-TRANSPORT]-STATE`` family).
    """
    original = synopsis.strip()
    text = original
    if name and text.startswith(name):
        text = text[len(name):]
    text = text.strip()

    first_token = original.split()[0] if original.split() else ""
    complex_syntax = bool(
        "[" in first_token and not first_token.startswith("[")
    )
    if complex_syntax:
        # Syntax such as wait-for[-TRANSPORT]-STATE cannot be modelled.
        return [], [], True

    scanner = _SynopsisScanner()
    fragments = scanner.scan(text) if text else []

    options = []
    positionals = []
    index = 0
    while index < len(fragments):
        word, optional, group, alt, nested = fragments[index]
        if word.startswith("-") and len(word) > 1:
            if "[" in word:
                word = word.split("[", 1)[0]
                if not word or word == "-":
                    index += 1
                    continue
            if _CLUSTER.fullmatch(word) and not word.startswith("--"):
                for char in word[1:]:
                    options.append(Option(
                        ("-" + char,), origin="synopsis",
                        exclusion_group=alt or "",
                    ))
                index += 1
                continue
            if "=" in word:
                flag, value_name = word.split("=", 1)
                choices, allow_custom = _choices_from_name(value_name)
                options.append(Option(
                    (flag,), takes_value=True, value_name=value_name,
                    choices=choices, allow_custom=allow_custom,
                    value_optional=nested,
                    exclusion_group=alt or "",
                ))
                index += 1
                continue
            takes_value = False
            value_name = ""
            value_optional = False
            consumed = 1
            if index + 1 < len(fragments):
                candidate = fragments[index + 1]
                same_group = candidate[2] == group
                if same_group and _looks_like_value(candidate):
                    takes_value = True
                    value_name = _strip_placeholder(candidate[0])
                    value_optional = candidate[4]
                    consumed = 2
            choices = _choices_from_text(value_name)
            allow_custom = False
            name_choices, name_custom = _choices_from_name(value_name)
            if not choices:
                choices = name_choices
                allow_custom = name_custom
            options.append(Option(
                (word,), takes_value=takes_value, value_name=value_name,
                value_optional=value_optional,
                choices=choices, allow_custom=allow_custom,
                exclusion_group=alt or "",
            ))
            index += consumed
            continue

        # Positional argument.
        multiple = word.endswith("...")
        cleaned = word.rstrip(".").strip()
        if cleaned.startswith("<") and cleaned.endswith(">"):
            cleaned = cleaned[1:-1]
        choices = ()
        allow_custom = False
        if "|" in cleaned:
            choices = tuple(part for part in cleaned.split("|") if part)
            cleaned = "VALUE"
        cleaned = re.sub(r"\[.*$", "", cleaned).strip() or word
        if cleaned.islower() and not multiple:
            # A literal keyword in the synopsis, such as `mdns check`.
            positionals.append(Positional(
                name="SUBCOMMAND",
                required=not optional,
                choices=(cleaned,),
            ))
            index += 1
            continue
        if cleaned and cleaned.upper() != cleaned:
            complex_syntax = True
        positionals.append(Positional(
            name=cleaned,
            required=not optional,
            multiple=multiple,
            choices=choices,
        ))
        index += 1
    return options, positionals, complex_syntax


def _looks_repeatable(description):
    lowered = (description or "").lower()
    return (
        "multiple times" in lowered
        or "repeatable" in lowered
        or "may be repeated" in lowered
    )


def _option_from_line(match):
    name = match.group("quoted") or match.group("plain")
    alt = match.group("alt")
    value = match.group("value") or match.group("eqvalue") or ""
    description_text = (match.group("desc") or "").strip()
    names = (name,) if not alt else (name, alt)
    choices = _choices_from_text(description_text)
    allow_custom = False
    if value:
        name_choices, name_custom = _choices_from_name(value)
        if not choices:
            choices = name_choices
            allow_custom = name_custom
    return Option(
        names=names,
        description=description_text,
        takes_value=bool(value),
        value_name=value or "",
        choices=choices,
        allow_custom=allow_custom,
        origin="help",
        repeatable=_looks_repeatable(description_text),
    )


def _split_body(lines):
    description = []
    notes = []
    options = []
    seen_option = False
    last_option = None
    last_indent = None
    for line in lines:
        match = _OPTION_LINE.match(line)
        indent = _indent(line)
        if match:
            option = _option_from_line(match)
            options.append(option)
            last_option = len(options) - 1
            last_indent = indent
            seen_option = True
            continue
        if not match:
            spaced = _OPTION_SPACED.match(line)
            if spaced:
                description_text = spaced.group("desc").strip()
                options.append(Option(
                    names=(spaced.group("plain"),),
                    description=description_text,
                    origin="help",
                    repeatable=_looks_repeatable(description_text),
                    choices=_choices_from_text(description_text),
                ))
                last_option = len(options) - 1
                last_indent = indent
                seen_option = True
                continue
        text = line.strip()
        if not text:
            continue
        if (seen_option and last_option is not None
                and last_indent is not None
                and indent > last_indent
                and not text.startswith("(")):
            current = options[last_option]
            merged_description = "{} {}".format(
                current.description, text
            ).strip()
            options[last_option] = current.with_description(
                merged_description,
                repeatable=current.repeatable or _looks_repeatable(text),
            )
            continue
        if seen_option:
            notes.append(text)
        else:
            description.append(text)
    return " ".join(description).strip(), options, notes


def _merge_option(existing, incoming):
    """Merge a described option into one we already know from the synopsis."""
    current = None
    for option in existing:
        if set(option.names) & set(incoming.names):
            current = option
            break
    if current is not None:
        names = list(current.names)
        for name in incoming.names:
            if name not in names:
                names.append(name)
        merged = Option(
            names=tuple(names),
            description=incoming.description or current.description,
            takes_value=current.takes_value or incoming.takes_value,
            value_name=incoming.value_name or current.value_name,
            value_optional=current.value_optional,
            choices=incoming.choices or current.choices,
            origin=current.origin,
            repeatable=current.repeatable or incoming.repeatable,
            exclusion_group=current.exclusion_group or incoming.exclusion_group,
            allow_custom=current.allow_custom or incoming.allow_custom,
        )
        # Drop a duplicate synopsis entry that documented the same flag
        # under its other spelling (for example -q and --quiet).
        for other in list(existing):
            if other is not current and set(other.names) & set(incoming.names):
                existing.remove(other)
        existing[existing.index(current)] = merged
        return
    existing.append(incoming)


def _blocks(lines):
    """Group section lines into (synopsis, body lines) blocks."""
    if not lines:
        return []
    indents = [_indent(line) for line in lines if line.strip()]
    if not indents:
        return []
    # Unindented prose (for example a "usage:" banner) is not an entry.
    indented = [value for value in indents if value > 0]
    base = min(indented) if indented else min(indents)
    blocks = []
    current = None
    for line in lines:
        if not line.strip():
            continue
        if _indent(line) == base:
            current = [line.strip(), []]
            blocks.append(current)
        elif current is not None:
            current[1].append(line)
    return [(head, body) for head, body in blocks]


def _looks_like_synopsis_continuation(text):
    tokens = text.split()
    if not tokens:
        return False
    first = tokens[0]
    if first.startswith("["):
        return True
    if first.startswith("<"):
        return True
    if _VALUE_PLACEHOLDER.match(first.rstrip("...")):
        return True
    return False


def _build_command(synopsis, body, group, source):
    # ADB puts the description on the same line as the synopsis, separated
    # by two or more spaces: " devices [-l]     list connected devices".
    parts = re.split(r"\s{2,}", synopsis.strip(), maxsplit=1)
    head = parts[0].strip()
    inline_description = parts[1].strip() if len(parts) > 1 else ""
    name = head.split()[0] if head.split() else ""
    if not name:
        return None
    name = name.split("[")[0].rstrip(":.,")
    if not name:
        return None
    # Some tools wrap a long synopsis over several lines. Continuation
    # lines start with "[" and appear before the description.
    continuation = []
    rest_body = []
    description_started = False
    for line in body:
        stripped = line.strip()
        if (not description_started and not rest_body
                and _looks_like_synopsis_continuation(stripped)):
            continuation.append(stripped)
            continue
        if stripped:
            description_started = True
            rest_body.append(line)
    if continuation:
        head = "{} {}".format(head, " ".join(continuation))

    options, positionals, complex_syntax = parse_synopsis(head, name)
    description, described, notes = _split_body(rest_body)
    if inline_description:
        description = " ".join(
            part for part in (inline_description, description) if part
        )
    for option in described:
        _merge_option(options, option)
    return CommandMetadata(
        name=name,
        description=description,
        synopsis=head,
        options=options,
        positionals=positionals,
        source=source,
        group=group,
        notes=notes,
        help_available=True,
        complex=complex_syntax,
    )


def _merge_variants(commands):
    """Merge repeated entries that share a command name.

    ADB documents some commands as several synopsis lines (for example
    ``forward --list`` and ``forward LOCAL REMOTE``). They are one command
    with several forms, so merge the data and keep the forms as variants.
    """
    merged = {}
    order = []
    for command in commands:
        existing = merged.get(command.name)
        if existing is None:
            merged[command.name] = command
            order.append(command.name)
            continue
        existing.variants.append(command.synopsis)
        existing.notes.extend(command.notes)
        if not existing.description:
            existing.description = command.description
        for option in command.options:
            _merge_option(existing.options, option)
        names = {item.name for item in existing.positionals}
        for positional in command.positionals:
            if positional.name == "SUBCOMMAND":
                current = next(
                    (item for item in existing.positionals
                     if item.name == "SUBCOMMAND"),
                    None,
                )
                if current is None:
                    positional.required = False
                    existing.positionals.append(positional)
                else:
                    merged_choices = tuple(dict.fromkeys(
                        current.choices + positional.choices
                    ))
                    current.choices = merged_choices
                    current.required = False
                continue
            if positional.name in names:
                current = next(
                    (item for item in existing.positionals
                     if item.name == positional.name)
                )
                if current.required and not positional.required:
                    current.required = False
                current.multiple = current.multiple or positional.multiple
                continue
            positional.required = False
            existing.positionals.append(positional)
        existing.complex = existing.complex or command.complex
        existing.help_available = existing.help_available or command.help_available
    return [merged[name] for name in order]


def _inherit_group_options(commands):
    """Share option descriptions between commands of the same group.

    ADB help documents the shared install flags once, under the last
    command of the family. Commands earlier in the group still accept
    those flags, so their descriptions are copied across.
    """
    pools = {}
    for command in commands:
        pools.setdefault(command.group, {})
        for option in command.options:
            if option.description:
                pools[command.group][option.name] = option

    for command in commands:
        pool = pools.get(command.group, {})
        if not pool:
            continue
        for name, source in pool.items():
            current = command.option(name)
            if current is not None:
                if not current.description:
                    index = command.options.index(current)
                    command.options[index] = current.with_description(
                        source.description, takes_value=source.takes_value,
                        value_name=source.value_name or current.value_name,
                        choices=source.choices or current.choices,
                        repeatable=(
                            current.repeatable or source.repeatable
                        ),
                        allow_custom=(
                            current.allow_custom or source.allow_custom
                        ),
                    )
                continue
            if _option_in_synopsis(command, source):
                command.options.append(Option(
                    names=source.names,
                    description=source.description,
                    takes_value=source.takes_value,
                    value_name=source.value_name,
                    choices=source.choices,
                    origin="help",
                    repeatable=source.repeatable,
                    allow_custom=source.allow_custom,
                ))


def _short_flag_clusters(synopsis):
    """Return the letters of combined short flags inside brackets."""
    letters = []
    for token in _TOKEN.findall(synopsis):
        if not token.startswith("["):
            continue
        inner = token.strip("[]")
        for cluster in _CLUSTER.findall(inner):
            letters.extend(cluster[1:])
    return letters


def _option_in_synopsis(command, option):
    if option.name in command.synopsis:
        return True
    if re.fullmatch(r"-[A-Za-z0-9]", option.name):
        return option.name[1] in _short_flag_clusters(command.synopsis)
    return False


def parse_adb_help(text):
    """Parse the output of ``adb --help``."""
    commands = []
    global_options = []
    notes = []
    group = ""
    lines = []

    def flush():
        if not lines:
            return
        if group == "global options":
            for synopsis, body in _blocks(lines):
                option, _, _ = _split_body(body)
                parsed, _, _ = parse_synopsis(synopsis, "")
                found = parsed[0] if parsed else None
                if found is None:
                    continue
                description = option[0] if option else ""
                global_options.append(Option(
                    names=found.names,
                    description=description or found.description,
                    takes_value=found.takes_value,
                    value_name=found.value_name,
                    origin="help",
                ))
        elif group == "environment variables":
            for synopsis, body in _blocks(lines):
                description = " ".join(
                    line.strip() for line in body if line.strip()
                )
                notes.append("{} {}".format(synopsis, description).strip())
        else:
            for synopsis, body in _blocks(lines):
                command = _build_command(synopsis, body, group, "adb-help")
                if command is not None:
                    commands.append(command)

    for raw in text.splitlines():
        line = raw.rstrip()
        if _is_section_header(line):
            flush()
            lines = []
            group = _clean_group(line)
            continue
        if not group:
            if line.strip():
                notes.append(line.strip())
            continue
        lines.append(line)
    flush()

    commands = _merge_variants(commands)
    _inherit_group_options(commands)
    # Repeated entries and inheritance may have added descriptions. Some
    # commands are written without a body; they still came from help.
    for command in commands:
        if command.synopsis:
            command.help_available = True
    return HelpDocument(
        commands=commands,
        global_options=global_options,
        notes=[note for note in notes if note],
    )


def parse_generic_help(text, source="help"):
    """Parse help text from any command, for example ``pm help``.

    The layout is detected from indentation. When no entries are found,
    a flag scanner extracts options from free-form help so the command is
    still partly usable.
    """
    commands = []
    group = ""
    lines = []

    def flush():
        if not lines:
            return
        for synopsis, body in _blocks(lines):
            command = _build_command(synopsis, body, group, source)
            if command is not None:
                command.help_available = True
                commands.append(command)

    for raw in text.splitlines():
        line = raw.rstrip()
        if _is_section_header(line):
            flush()
            lines = []
            group = _clean_group(line)
            continue
        lines.append(line)
    flush()

    if commands:
        commands = _merge_variants(commands)
    valid_commands = [
        command for command in commands if not command.name.startswith("-")
    ]
    def has_structured_metadata(command):
        if command.options:
            return True
        return any(
            positional.name != "SUBCOMMAND"
            for positional in command.positionals
        )

    fallback_needed = (
        not valid_commands
        or all(
            not has_structured_metadata(command)
            for command in valid_commands
        )
    )
    if fallback_needed:
        options = scan_flags(text)
        if options:
            command = CommandMetadata(
                name="",
                description=_first_line(text),
                options=options,
                source=source,
                help_available=True,
            )
            commands = [command]
        elif not valid_commands:
            commands = []
    return HelpDocument(commands=commands)


def _first_line(text):
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return ""


_FLAG_SCAN = re.compile(
    r"^\s*(?P<flags>(?:-{1,2}[\w-]+(?:[= ]<[^>]+>|[= ][A-Z][\w|]+)?"
    r"(?:,\s*)?)+)\s{2,}(?P<desc>\S.*)$"
)


def scan_flags(text):
    """Extract flag/description pairs from free-form help text."""
    options = []
    for line in text.splitlines():
        match = _FLAG_SCAN.match(line)
        if not match:
            continue
        flags = match.group("flags").strip()
        description = match.group("desc").strip()
        for part in flags.split(","):
            part = part.strip()
            if not part.startswith("-"):
                continue
            pieces = part.replace("=", " ").replace("<", " ").replace(">", " ").split()
            name = pieces[0]
            value_name = pieces[1] if len(pieces) > 1 else ""
            choices, allow_custom = _choices_from_name(value_name)
            options.append(Option(
                names=(name,),
                description=description,
                takes_value=bool(value_name),
                value_name=value_name,
                choices=choices or _choices_from_text(description),
                origin="scan",
                allow_custom=allow_custom,
                repeatable=_looks_repeatable(description),
            ))
    return options


def parse_choice_list(text):
    """Parse a list of one-word entries, for example ``dumpsys -l`` output."""
    names = []
    for line in text.splitlines():
        name = line.strip()
        if not name or " " in name:
            continue
        if name.startswith("-"):
            continue
        names.append(name)
    return names
