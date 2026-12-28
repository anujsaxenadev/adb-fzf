import os
import unittest

from adb_fzf.discovery.parser import (
    parse_adb_help,
    parse_choice_list,
    parse_generic_help,
    parse_synopsis,
    scan_flags,
)

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    with open(os.path.join(FIXTURES, name), "r", encoding="utf-8") as handle:
        return handle.read()


class AdbTopLevelParserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = parse_adb_help(fixture("adb-37.0.1-help.txt"))
        cls.commands = {command.name: command for command in cls.document.commands}

    def test_discovers_full_command_surface(self):
        self.assertGreaterEqual(len(self.document.commands), 35)
        for name in (
            "devices", "connect", "disconnect", "pair", "install",
            "uninstall", "shell", "logcat", "push", "pull", "forward",
            "reverse", "reboot", "sideload", "bugreport", "sync", "emu",
            "root", "remount", "tcpip", "wait-for", "keygen", "mdns",
        ):
            self.assertIn(name, self.commands)

    def test_groups_come_from_help_sections(self):
        self.assertEqual(self.commands["connect"].group, "networking")
        self.assertEqual(self.commands["push"].group, "file transfer")
        self.assertEqual(self.commands["install"].group, "app installation")

    def test_inline_description_is_not_a_positional(self):
        devices = self.commands["devices"]
        self.assertEqual(devices.description, "list connected devices (-l for long output)")
        self.assertEqual([pos.name for pos in devices.positionals], [])
        self.assertTrue(devices.option("-l"))

    def test_install_options_and_positional(self):
        install = self.commands["install"]
        self.assertTrue(install.option("-r").description.startswith("replace existing"))
        self.assertTrue(install.option("-g"))
        self.assertFalse(install.option("-r").takes_value)
        self.assertEqual([pos.name for pos in install.positionals], ["PACKAGE"])
        self.assertTrue(install.positionals[0].required)

    def test_combined_short_flags_are_expanded(self):
        install = self.commands["install"]
        for flag in ("-l", "-r", "-t", "-s", "-d", "-g"):
            self.assertIsNotNone(install.option(flag), flag)
        shell = self.commands["shell"]
        self.assertTrue(shell.option("-T"))
        self.assertTrue(shell.option("-t"))

    def test_option_with_value(self):
        shell = self.commands["shell"]
        option = shell.option("-e")
        self.assertTrue(option.takes_value)
        self.assertEqual(option.value_name, "ESCAPE")
        abi = self.commands["install-multi-package"].option("--abi")
        self.assertTrue(abi.takes_value)
        self.assertEqual(abi.value_name, "ABI")

    def test_option_descriptions_are_shared_across_a_group(self):
        install = self.commands["install"]
        self.assertTrue(install.option("-r").description)
        self.assertTrue(install.option("-g").description)

    def test_choice_list_from_description(self):
        sync = self.commands["sync"]
        self.assertIn("all", sync.positionals[0].choices)
        self.assertIn("vendor", sync.positionals[0].choices)

    def test_variants_are_merged(self):
        forward = self.commands["forward"]
        self.assertTrue(forward.variants)
        self.assertTrue(forward.option("--list"))
        self.assertTrue(forward.option("--remove"))
        names = [pos.name for pos in forward.positionals]
        self.assertIn("LOCAL", names)
        self.assertIn("REMOTE", names)

    def test_optional_positional(self):
        disconnect = self.commands["disconnect"]
        self.assertEqual(len(disconnect.positionals), 1)
        self.assertFalse(disconnect.positionals[0].required)

    def test_literal_keywords_become_choices(self):
        mdns = self.commands["mdns"]
        self.assertEqual(mdns.positionals[0].name, "SUBCOMMAND")
        self.assertEqual(set(mdns.positionals[0].choices), {"check", "services"})

    def test_unmodelled_syntax_is_marked_partial(self):
        wait_for = self.commands["wait-for"]
        self.assertTrue(wait_for.complex)
        self.assertEqual(wait_for.status(), "partial")
        self.assertEqual(wait_for.options, [])

    def test_multiline_description(self):
        bugreport = self.commands["bugreport"]
        self.assertIn("default=bugreport.zip", bugreport.description)
        self.assertIn("saved in that directory", bugreport.description)

    def test_global_options(self):
        names = [option.names[0] for option in self.document.global_options]
        self.assertIn("-a", names)
        self.assertIn("-s", names)
        self.assertIn("--one-device", names)
        serial = next(o for o in self.document.global_options if o.names[0] == "-s")
        self.assertTrue(serial.takes_value)
        self.assertEqual(serial.value_name, "SERIAL")

    def test_unknown_syntax_is_preserved_as_notes(self):
        notes = " ".join(self.commands["install-multi-package"].notes)
        self.assertIn("See also", notes)

    def test_no_command_lost_between_sections(self):
        for command in self.document.commands:
            self.assertTrue(command.name)

    def test_empty_and_malformed_input(self):
        for text in ("", "\n\n", "not help output", "global options:\n"):
            document = parse_adb_help(text)
            self.assertEqual(document.commands, [])

    def test_unbalanced_brackets_do_not_raise(self):
        text = """Android Debug Bridge version 1.0.41

general commands:
 devices [[-l]             list devices
 install [-r PACKAGE
     install it
"""
        document = parse_adb_help(text)
        self.assertTrue(document.commands)


class OlderHelpFormatTests(unittest.TestCase):
    def test_older_platform_tools(self):
        document = parse_adb_help(fixture("adb-31-help.txt"))
        commands = {command.name: command for command in document.commands}
        self.assertIn("install", commands)
        self.assertNotIn("--abi", commands["install"].synopsis)
        self.assertTrue(commands["install"].option("-r"))
        self.assertTrue(commands["push"].option("--sync"))
        self.assertEqual(commands["connect"].positionals[0].name, "HOST")


class GenericHelpParserTests(unittest.TestCase):
    def test_device_pm_help(self):
        document = parse_generic_help(fixture("pm-help-device.txt"))
        commands = {command.name: command for command in document.commands}
        self.assertIn("install", commands)
        self.assertIn("clear", commands)
        self.assertTrue(commands["path"].option("--user").takes_value)
        self.assertEqual(
            [pos.name for pos in commands["path"].positionals], ["PACKAGE"]
        )
        names = [pos.name for pos in commands["install"].positionals]
        self.assertIn("PATH", names)
        self.assertTrue(commands["install"].option("-r"))

    def test_generic_help_detects_two_space_indentation(self):
        text = """Tool commands:
  alpha [-q] FILE
    do alpha
  beta
    do beta
"""
        document = parse_generic_help(text)
        self.assertEqual([c.name for c in document.commands], ["alpha", "beta"])
        self.assertTrue(document.commands[0].option("-q"))

    def test_unknown_format_falls_back_to_flag_scan(self):
        text = """usage: mystery [options]
  -a, --all          show all items
  -n <count>         limit the count
"""
        document = parse_generic_help(text)
        self.assertEqual(len(document.commands), 1)
        options = {option.names[0]: option for option in document.commands[0].options}
        self.assertIn("-a", options)
        self.assertTrue(options["-n"].takes_value)

    def test_flag_scan_ignores_prose(self):
        text = "some text\n-a is not really an option line\n"
        self.assertEqual(scan_flags(text), [])

    def test_unicode_description(self):
        text = """Tool commands:
  echo TEXT
    печатает текст ✓
"""
        document = parse_generic_help(text)
        self.assertEqual(document.commands[0].description, "печатает текст ✓")

    def test_empty_output(self):
        self.assertEqual(parse_generic_help("").commands, [])

    def test_choice_list(self):
        self.assertEqual(
            parse_choice_list("activity\npackage\n\n  window\nbad name\n"),
            ["activity", "package", "window"],
        )


class SynopsisTests(unittest.TestCase):
    def test_value_with_equals(self):
        options, positionals, _ = parse_synopsis("logcat --pid=PID", "logcat")
        self.assertTrue(options[0].takes_value)
        self.assertEqual(options[0].value_name, "PID")
        self.assertEqual(positionals, [])

    def test_optional_flag_does_not_take_next_positional(self):
        options, positionals, _ = parse_synopsis(
            "install [--instant] PACKAGE", "install"
        )
        self.assertFalse(options[0].takes_value)
        self.assertEqual([pos.name for pos in positionals], ["PACKAGE"])

    def test_nested_bracket_in_positional(self):
        _, positionals, _ = parse_synopsis(
            "disconnect [HOST[:PORT]]", "disconnect"
        )
        self.assertEqual(len(positionals), 1)
        self.assertEqual(positionals[0].name, "HOST")

    def test_multiple_positional(self):
        _, positionals, _ = parse_synopsis(
            "push LOCAL... REMOTE", "push"
        )
        self.assertTrue(positionals[0].multiple)
        self.assertFalse(positionals[1].multiple)

    def test_positional_with_spaces(self):
        _, positionals, _ = parse_synopsis(
            "pair HOST [PAIRING CODE]", "pair"
        )
        self.assertEqual(positionals[1].name, "PAIRING CODE")
        self.assertFalse(positionals[1].required)


if __name__ == "__main__":
    unittest.main()
