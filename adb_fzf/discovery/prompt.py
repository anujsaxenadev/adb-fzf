"""Generic interactive prompt built from discovered metadata.

The prompter picks the control that fits the metadata:

* boolean option      -> multi-select list entry
* option with value   -> value prompt, with a picker when choices exist
* repeated option     -> value prompt until an empty answer
* mutually exclusive  -> selection is checked, not silently accepted
* positional with value list -> fuzzy picker
* multiple positional -> repeated prompt until an empty answer
* child commands      -> fuzzy selector, then configure the child
* free-form value     -> text input

It returns an argument array. It never runs a command and never builds a
shell string, so it is easy to test.
"""

from ..errors import SelectionCancelled, UsageError
from .builder import CommandBuilder
from .models import CommandMetadata


class Prompter:
    def __init__(self, ui, resolver, out=print, ask=input):
        self.ui = ui
        self.resolver = resolver
        self._out = out
        self._ask = ask

    def configure(self, command, base=None):
        """Return the argument array the user configured.

        ``base`` is the command path before ``command.name``. It is used
        for nested device commands, for example ``["shell", "pm"]``.
        """
        if not isinstance(command, CommandMetadata):
            raise TypeError("command must be CommandMetadata")
        if command.children:
            child, args = self._select_child(command)
            if child is not None:
                prefix = list(base or ()) + [command.name]
                return self.configure(child, base=prefix)
        builder = CommandBuilder(
            list(base or ()) if base is not None else [command.name]
        )
        if base is not None:
            builder.add_value(command.name)
        options = self._select_options(command)
        for option in options:
            if option.takes_value:
                if option.repeatable:
                    self._add_repeated_option(builder, option)
                    continue
                value = self.resolver.for_option(
                    option, optional_skip=option.value_optional
                )
                if value is None or value == "":
                    if option.value_optional:
                        builder.add_flag(option, None)
                        continue
                    raise UsageError(
                        "Option {} needs a value.".format(option.name)
                    )
                builder.add_flag(option, value)
            else:
                builder.add_flag(option)

        for positional in command.positionals:
            if positional.multiple:
                for value in self._collect_many(positional):
                    builder.add_value(value)
                continue
            value = self.resolver.for_positional(
                positional, optional_skip=not positional.required
            )
            if value is None or value == "":
                if positional.required:
                    raise UsageError(
                        "{} is required.".format(positional.name)
                    )
                continue
            builder.add_value(value)
        return builder.build()

    def _select_child(self, command):
        labels = [
            child.label() if child.description else child.name
            for child in command.children
        ]
        if len(labels) == 1:
            return command.children[0], labels
        selected = self.ui.pick(
            labels, prompt="Select {}".format(command.name),
            header=command.synopsis or command.name,
        )
        for child, label in zip(command.children, labels):
            if label == selected:
                return child, labels
        raise SelectionCancelled()

    def _select_options(self, command):
        if not command.options:
            return []
        labels = [option.label() for option in command.options]
        by_label = {option.label(): option for option in command.options}
        header = "{}  (TAB selects, ENTER continues, ESC to cancel)".format(
            command.synopsis or command.name
        )
        selected = self.ui.pick_multi(
            labels, prompt="Select options", header=header
        )
        # Keep the order from the help text, not the order of selection.
        chosen = [
            by_label[label] for label in selected if label in by_label
        ]
        order = {id(option): index for index, option in enumerate(command.options)}
        chosen.sort(key=lambda option: order.get(id(option), 0))
        self._check_exclusions(chosen)
        return chosen

    def _check_exclusions(self, chosen):
        groups = {}
        for option in chosen:
            if not option.exclusion_group:
                continue
            groups.setdefault(option.exclusion_group, []).append(option)
        for options in groups.values():
            if len(options) > 1:
                names = ", ".join(option.name for option in options)
                raise UsageError(
                    "Options are mutually exclusive: {}.".format(names)
                )

    def _add_repeated_option(self, builder, option):
        values = []
        while True:
            value = self.resolver.for_option(option, optional_skip=True)
            if value is None or str(value) == "":
                break
            values.append(str(value))
        if not values:
            if option.value_optional:
                builder.add_flag(option, None)
                return
            raise UsageError("Option {} needs a value.".format(option.name))
        for value in values:
            builder.add_flag(option, value)

    def _collect_many(self, positional):
        values = []
        while True:
            value = self.resolver.for_positional(
                positional, optional_skip=True
            )
            if value is None or str(value) == "":
                break
            values.append(str(value))
        if positional.required and not values:
            raise UsageError("{} is required.".format(positional.name))
        return values
