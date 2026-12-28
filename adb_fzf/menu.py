"""Default interactive command menu.

The menu is built from the argparse command tree, so new commands appear
automatically. It runs with fzf when available, or as a numbered prompt.
"""

import argparse
import shlex
from argparse import _SubParsersAction

from .errors import SelectionCancelled


class ArgSpec:
    """One required positional argument for a menu action."""

    def __init__(self, dest, metavar, choices=None, multiple=False,
                 remainder=False):
        self.dest = dest
        self.metavar = metavar
        self.choices = choices
        self.multiple = multiple
        self.remainder = remainder


class MenuAction:
    def __init__(self, group, name, summary, args):
        self.group = group
        self.name = name
        self.summary = summary
        self.args = args

    @property
    def tokens(self):
        return [self.group, self.name] if self.group else [self.name]

    @property
    def label(self):
        parts = [self.name]
        for spec in self.args:
            if spec.choices:
                parts.append("<{}>".format("|".join(spec.choices)))
            elif spec.remainder:
                parts.append("[{}]".format(spec.metavar))
            else:
                parts.append("<{}>".format(spec.metavar))
        command = "{} {}".format(self.group, " ".join(parts)) if self.group else " ".join(parts)
        return "{} - {}".format(command, self.summary)


class MenuGroup:
    def __init__(self, name, summary, actions):
        self.name = name
        self.summary = summary
        self.actions = actions

    @property
    def label(self):
        return "{} - {}".format(self.name, self.summary)


def _help_map(subparsers_action):
    mapping = {}
    for choice in getattr(subparsers_action, "_choices_actions", []):
        mapping[choice.dest] = choice.help
    return mapping


def _arg_specs(subparser):
    specs = []
    for action in subparser._actions:
        if action.option_strings or isinstance(action, _SubParsersAction):
            continue
        if action.dest == "help":
            continue
        nargs = action.nargs
        if nargs in (argparse.OPTIONAL, argparse.ZERO_OR_MORE):
            continue
        remainder = nargs == argparse.REMAINDER
        multiple = nargs == argparse.ONE_OR_MORE
        metavar = action.metavar or action.dest.upper()
        specs.append(
            ArgSpec(
                dest=action.dest,
                metavar=metavar,
                choices=list(action.choices) if action.choices else None,
                multiple=multiple,
                remainder=remainder,
            )
        )
    return specs


def collect_menu(parser):
    """Build MenuGroup objects from the parser's subcommand tree."""
    groups = []
    for action in parser._actions:
        if not isinstance(action, _SubParsersAction):
            continue
        helps = _help_map(action)
        for name, sub in action.choices.items():
            nested = [a for a in sub._actions if isinstance(a, _SubParsersAction)]
            summary = helps.get(name) or sub.description or name
            if nested:
                actions = []
                for nested_action in nested:
                    leaf_helps = _help_map(nested_action)
                    for leaf_name, leaf in nested_action.choices.items():
                        actions.append(
                            MenuAction(
                                group=name,
                                name=leaf_name,
                                summary=leaf_helps.get(leaf_name) or leaf_name,
                                args=_arg_specs(leaf),
                            )
                        )
                groups.append(MenuGroup(name, summary, actions))
            else:
                leaf = MenuAction(
                    group=None,
                    name=name,
                    summary=summary,
                    args=_arg_specs(sub),
                )
                groups.append(MenuGroup(name, summary, [leaf]))
    return groups


def _choose_numbered(items, labels, prompt, input_fn, out):
    for index, label in enumerate(labels, 1):
        out("{}) {}".format(index, label))
    while True:
        try:
            answer = input_fn("{} [1-{}]: ".format(prompt, len(labels)))
        except EOFError:
            return None
        answer = answer.strip()
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(labels):
            return items[int(answer) - 1]
        out("Invalid choice: {}".format(answer))


def choose_numbered(items, labels, prompt, input_fn, out):
    """Public numbered picker used by the default menu."""
    return _choose_numbered(items, labels, prompt, input_fn, out)


class Menu:
    def __init__(self, parser):
        self.groups = collect_menu(parser)

    def run_fzf(self, ui, input_fn=None):
        if input_fn is None:
            input_fn = input
        try:
            selected = ui.pick(
                [group.label for group in self.groups],
                prompt="Select command",
                header="adb-fzf commands",
            )
        except SelectionCancelled:
            return None
        group = next(g for g in self.groups if g.label == selected)
        if len(group.actions) == 1 and group.actions[0].group is None:
            action = group.actions[0]
        else:
            try:
                selected_action = ui.pick(
                    [item.label for item in group.actions],
                    prompt="Select action",
                    header=group.label,
                )
            except SelectionCancelled:
                return None
            action = next(a for a in group.actions if a.label == selected_action)
        return self._collect(
            action,
            pick_choice=lambda spec: self._pick_choice_fzf(ui, spec),
            input_fn=input_fn,
        )

    @staticmethod
    def _pick_choice_fzf(ui, spec):
        try:
            return ui.pick(list(spec.choices), prompt=spec.metavar)
        except SelectionCancelled:
            return None

    def run_numbered(self, input_fn=None, out=print):
        if input_fn is None:
            input_fn = input
        group = _choose_numbered(
            self.groups,
            [item.label for item in self.groups],
            "Choose a command",
            input_fn,
            out,
        )
        if group is None:
            return None
        if len(group.actions) == 1 and group.actions[0].group is None:
            action = group.actions[0]
        else:
            action = _choose_numbered(
                group.actions,
                [item.label for item in group.actions],
                "Select an action",
                input_fn,
                out,
            )
            if action is None:
                return None

        def pick_choice(spec):
            choices = list(spec.choices)
            return _choose_numbered(
                choices, choices, "Select {}".format(spec.metavar), input_fn, out
            )

        return self._collect(action, pick_choice, input_fn)

    def _collect(self, action, pick_choice, input_fn):
        tokens = list(action.tokens)
        for spec in action.args:
            if spec.choices:
                value = pick_choice(spec)
                if value is None:
                    return None
            else:
                try:
                    value = input_fn("{}: ".format(spec.metavar))
                except EOFError:
                    return None
                if value is None:
                    return None
                if not spec.remainder and not value.strip():
                    return None
            if spec.remainder or spec.multiple:
                try:
                    tokens.extend(shlex.split(value))
                except ValueError:
                    return None
            elif value:
                tokens.append(value)
        return tokens
