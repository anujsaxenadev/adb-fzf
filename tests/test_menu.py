import contextlib
import io
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

from adb_fzf import cli
from adb_fzf.adapters.fzf import SelectionCancelled
from adb_fzf.cli import build_parser
from adb_fzf.menu import Menu, collect_menu


class FakeUI:
    """Pick labels by prefix; records every picker call."""

    def __init__(self, choices, available=True):
        self.choices = list(choices)
        self._available = available
        self.calls = []

    def available(self):
        return self._available

    def pick(self, items, prompt="Select", header=None, query=None):
        items = list(items)
        self.calls.append((prompt, items))
        if not self.choices:
            raise SelectionCancelled()
        wanted = self.choices.pop(0)
        if wanted is None:
            raise SelectionCancelled()
        for item in items:
            if item.startswith(wanted):
                return item
        raise AssertionError("no item starts with {!r} in {!r}".format(wanted, items))


class MenuTests(unittest.TestCase):
    def setUp(self):
        self.parser = build_parser()

    def test_menu_lists_all_top_level_commands(self):
        groups = collect_menu(self.parser)
        self.assertEqual(
            [group.name for group in groups],
            [
                "device", "app", "debug", "file", "util", "mirror",
                "explore", "discover", "raw",
            ],
        )
        for group in groups:
            self.assertTrue(group.actions, group.name)

    def test_fzf_menu_runs_action_without_arguments(self):
        menu = Menu(self.parser)
        ui = FakeUI(["device -", "device pick"])
        tokens = menu.run_fzf(ui)
        self.assertEqual(tokens, ["device", "pick"])
        args = self.parser.parse_args(tokens)
        self.assertIs(args.handler, cli.build_parser().parse_args(["device", "pick"]).handler)

    def test_fzf_menu_prompts_required_argument(self):
        menu = Menu(self.parser)
        ui = FakeUI(["device -", "device use"])
        tokens = menu.run_fzf(ui, input_fn=lambda prompt: "emulator-5554")
        self.assertEqual(tokens, ["device", "use", "emulator-5554"])

    def test_fzf_menu_uses_picker_for_choices(self):
        menu = Menu(self.parser)
        ui = FakeUI(["util -", "util wifi", "toggle"])
        tokens = menu.run_fzf(ui)
        self.assertEqual(tokens, ["util", "wifi", "toggle"])
        self.assertEqual(ui.calls[-1][0], "STATE")
        self.assertEqual(ui.calls[-1][1], ["on", "off", "toggle"])

    def test_fzf_menu_raw_passthrough_arguments(self):
        menu = Menu(self.parser)
        ui = FakeUI(["raw -"])
        tokens = menu.run_fzf(
            ui, input_fn=lambda prompt: "shell getprop ro.product.model"
        )
        self.assertEqual(tokens, ["raw", "shell", "getprop", "ro.product.model"])
        self.assertEqual(len(ui.calls), 1)

    def test_fzf_menu_cancel_returns_none(self):
        menu = Menu(self.parser)
        ui = FakeUI([None])
        self.assertIsNone(menu.run_fzf(ui))

    def test_numbered_menu_runs_action_with_prompts(self):
        menu = Menu(self.parser)
        answers = iter(["1", "3", "emulator-5554"])
        output = []
        tokens = menu.run_numbered(
            input_fn=lambda prompt: next(answers), out=output.append
        )
        self.assertEqual(tokens, ["device", "use", "emulator-5554"])
        joined = "\n".join(output)
        self.assertIn("device", joined)
        self.assertIn("device use", joined)

    def test_numbered_menu_choices(self):
        menu = Menu(self.parser)
        answers = iter(["5", "3", "1"])
        tokens = menu.run_numbered(
            input_fn=lambda prompt: next(answers), out=lambda text: None
        )
        self.assertEqual(tokens, ["util", "wifi", "on"])

    def test_numbered_menu_invalid_then_valid(self):
        menu = Menu(self.parser)
        answers = iter(["99", "1", "1"])
        output = []
        tokens = menu.run_numbered(
            input_fn=lambda prompt: next(answers), out=output.append
        )
        self.assertEqual(tokens, ["device", "list"])
        self.assertTrue(any("Invalid choice" in line for line in output))

    def test_numbered_menu_empty_input_cancels(self):
        menu = Menu(self.parser)
        self.assertIsNone(
            menu.run_numbered(
                input_fn=lambda prompt: "", out=lambda text: None
            )
        )

    def test_numbered_menu_eof_cancels(self):
        menu = Menu(self.parser)

        def eof(prompt):
            raise EOFError()

        self.assertIsNone(menu.run_numbered(input_fn=eof, out=lambda text: None))


FAKE_ADB = """#!/bin/sh
case "$*" in
  "devices")
    printf 'List of devices attached\\nemulator-5554\\tdevice\\n'
    ;;
  *)
    printf 'ok\\n'
    ;;
esac
"""


class MissingFzfFallbackTests(unittest.TestCase):
    def test_missing_fzf_falls_back_to_numbered_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = os.path.join(tmp, "bin")
            os.mkdir(bin_dir)
            adb_path = os.path.join(bin_dir, "adb")
            with open(adb_path, "w") as handle:
                handle.write(FAKE_ADB)
            os.chmod(adb_path, os.stat(adb_path).st_mode | stat.S_IEXEC)
            env = {
                "PATH": bin_dir + os.pathsep + os.path.dirname(sys.executable)
                + os.pathsep + "/usr/bin:/bin",
                "ADB_FZF_CONFIG": os.path.join(tmp, "state.json"),
            }

            class UnavailableFzf:
                def available(self):
                    return False

                def pick(self, *args, **kwargs):
                    raise AssertionError("fzf picker must not be used")

            parser = build_parser()
            args = parser.parse_args([])
            answers = iter(["1", "1"])
            output = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(cli, "FzfUI", UnavailableFzf), \
                    mock.patch.object(sys.stdin, "isatty", return_value=True), \
                    mock.patch("builtins.input", side_effect=lambda p="": next(answers)), \
                    contextlib.redirect_stdout(output):
                code = cli._run_default_menu(parser, args)
            self.assertEqual(code, 0)
            text = output.getvalue()
            self.assertIn("numbered menu", text)
            self.assertIn("emulator-5554 (device)", text)


if __name__ == "__main__":
    unittest.main()
