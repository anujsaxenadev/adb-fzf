import unittest

from adb_fzf.discovery.parser import (
    parse_adb_help,
    parse_choice_list,
    parse_generic_help,
    parse_synopsis,
    scan_flags,
)


class AdditionalParserTests(unittest.TestCase):
    def test_short_and_long_names_merge_without_duplicates(self):
        document = parse_adb_help(
            "general commands:\n"
            " frobnicate [-q] [--quiet]\n"
            "     run the tool\n"
            "     -q, --quiet: suppress output\n"
        )
        command = document.commands[0]
        self.assertEqual(len(command.options), 1)
        option = command.option("--quiet")
        self.assertEqual(option.names, ("-q", "--quiet"))
        self.assertEqual(option.description, "suppress output")

    def test_long_option_with_equals_and_value(self):
        options, positionals, _ = parse_synopsis(
            "logcat --pid=123 --tag TAG", "logcat"
        )
        self.assertTrue(options[0].takes_value)
        self.assertEqual(options[0].value_name, "123")
        self.assertTrue(options[1].takes_value)
        self.assertEqual(options[1].value_name, "TAG")
        self.assertEqual(positionals, [])

    def test_optional_option_value_is_marked(self):
        options, _, _ = parse_synopsis(
            "pm install [--enable-rollback [0/1/2]]", "pm"
        )
        option = next(o for o in options if o.name == "--enable-rollback")
        self.assertTrue(option.takes_value)
        self.assertTrue(option.value_optional)
        self.assertEqual(option.choices, ("0", "1", "2"))

    def test_mixed_choices_allow_custom_value(self):
        options, _, _ = parse_synopsis(
            "pm install [--user USER_ID|all|current] PACKAGE", "pm"
        )
        option = options[0]
        self.assertEqual(option.choices, ("all", "current"))
        self.assertTrue(option.allow_custom)
        self.assertEqual(option.value_name, "USER_ID|all|current")

    def test_mutually_exclusive_alternatives_are_all_kept(self):
        options, _, _ = parse_synopsis(
            "job [--cancel | --disable | --enable]", "job"
        )
        self.assertEqual(
            [option.name for option in options],
            ["--cancel", "--disable", "--enable"],
        )
        groups = {option.exclusion_group for option in options}
        self.assertEqual(len(groups), 1)
        self.assertNotIn("", groups)

    def test_combined_short_flags_are_not_mutually_exclusive(self):
        options, _, _ = parse_synopsis("install [-rtsdg] PACKAGE", "install")
        self.assertEqual(
            [option.name for option in options],
            ["-r", "-t", "-s", "-d", "-g"],
        )
        self.assertTrue(all(not o.exclusion_group for o in options))

    def test_repeated_option_description(self):
        document = parse_generic_help(
            "Tool commands:\n"
            "  dexopt [-r REASON] [--package PACKAGE_NAME]\n"
            "    run dexopt\n"
            "    --package PACKAGE_NAME: package to dexopt. This flag can be\n"
            "      passed multiple times, to specify multiple packages.\n"
        )
        option = document.commands[0].option("--package")
        self.assertTrue(option.repeatable)
        self.assertIn("multiple packages", option.description)

    def test_multiline_option_description_is_joined(self):
        document = parse_generic_help(
            "Tool commands:\n"
            "  alpha [-x VALUE]\n"
            "    do alpha\n"
            "    -x VALUE: first part\n"
            "        second part\n"
        )
        option = document.commands[0].option("-x")
        self.assertEqual(option.description, "first part second part")

    def test_example_lines_are_not_options(self):
        document = parse_adb_help(
            "general commands:\n"
            " sample [-a]\n"
            "     show sample\n"
            "     -a: real option\n"
            "     Example: adb sample -a file\n"
            "     -r is prose, not an option\n"
        )
        command = document.commands[0]
        self.assertEqual([option.name for option in command.options], ["-a"])
        notes = " ".join(command.notes)
        self.assertIn("Example", notes)

    def test_help_without_indentation_still_scans_flags(self):
        text = "mystery tool\n-b, --brief    use brief output\n"
        document = parse_generic_help(text)
        self.assertEqual(len(document.commands), 1)
        options = {o.name: o for o in document.commands[0].options}
        self.assertIn("-b", options)
        self.assertTrue(options["-b"].takes_value is False)

    def test_flag_scan_with_equals_and_angle_value(self):
        options = scan_flags(
            "usage: tool [options]\n"
            "  --count=<N>    set count\n"
            "  --name NAME    set name\n"
        )
        by_name = {option.name: option for option in options}
        self.assertEqual(by_name["--count"].takes_value, True)
        self.assertEqual(by_name["--count"].value_name, "N")
        self.assertEqual(by_name["--name"].value_name, "NAME")

    def test_malformed_and_unbalanced_brackets_do_not_raise(self):
        for synopsis in (
            "tool [[-x]",
            "tool [-x VALUE",
            "tool ] -y [",
            "tool ...",
        ):
            options, positionals, _ = parse_synopsis(synopsis, "tool")
            self.assertIsInstance(options, list)
            self.assertIsInstance(positionals, list)

    def test_large_help_output(self):
        lines = ["general commands:"]
        for index in range(300):
            lines.append(" command{} [-x]".format(index))
            lines.append("     run command {}".format(index))
        document = parse_adb_help("\n".join(lines))
        self.assertEqual(len(document.commands), 300)
        self.assertEqual(document.commands[0].name, "command0")
        self.assertEqual(document.commands[299].name, "command299")

    def test_generic_nested_tool_help(self):
        text = (
            "ART service commands:\n"
            "  cancel JOB_ID\n"
            "    Cancel a job\n"
            "  cleanup\n"
            "    Cleanup obsolete files\n"
            "  on-ota-staged [--slot SLOT | --start]\n"
            "    Notify ART\n"
        )
        document = parse_generic_help(text)
        by_name = {command.name: command for command in document.commands}
        self.assertIn("cancel", by_name)
        self.assertIn("cleanup", by_name)
        staged = by_name["on-ota-staged"]
        self.assertEqual(
            [option.name for option in staged.options],
            ["--slot", "--start"],
        )

    def test_choice_list_ignores_headers_and_spaces(self):
        self.assertEqual(
            parse_choice_list("activity\npackage\nCurrently running services:\n"),
            ["activity", "package"],
        )


if __name__ == "__main__":
    unittest.main()
