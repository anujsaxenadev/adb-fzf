import json
import os
import stat
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from adb_fzf import cli
from adb_fzf.adapters.adb import AdbClient
from adb_fzf.adapters.fzf import TextUI
from adb_fzf.adapters.process import RunResult, run_process
from adb_fzf.commands import explore as explore_cmd
from adb_fzf.discovery.adapters import (
    CUSTOM_CHOICE,
    SKIP_CHOICE,
    ValueResolver,
)
from adb_fzf.discovery.builder import CommandBuilder
from adb_fzf.discovery.cache import DiscoveryCache
from adb_fzf.discovery.device import DeviceDiscovery
from adb_fzf.discovery.models import (
    Catalog,
    CommandMetadata,
    Option,
    Positional,
    SCHEMA_VERSION,
)
from adb_fzf.discovery.prompt import Prompter
from adb_fzf.discovery.safety import (
    assess,
    format_array,
    format_command,
    is_destructive,
)
from adb_fzf.discovery.source import (
    AdbCapabilityDiscovery,
    HelpResult,
    SubprocessHelpRunner,
    cache_key,
    parse_version_output,
)
from adb_fzf.errors import (
    AdbError,
    SelectionCancelled,
    UsageError,
)

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    with open(os.path.join(FIXTURES, name), "r", encoding="utf-8") as handle:
        return handle.read()


VERSION_TEXT = (
    "Android Debug Bridge version 1.0.41\n"
    "Version 37.0.1-15733141\n"
    "Installed as /opt/bin/adb\n"
    "Running on Darwin 27.2.0 (arm64)\n"
)


class ScriptRunner:
    def __init__(self, responses=None, default=None):
        self.responses = dict(responses or {})
        self.default = default or HelpResult(1, "", "error: no help")
        self.calls = []

    def run(self, args, timeout=None):
        key = tuple(args)
        self.calls.append((key, timeout))
        value = self.responses.get(key)
        if value is None:
            value = self.default
        if callable(value):
            value = value(args, timeout)
        return value


class RecordingUI:
    def __init__(self, picks=None, multi=None, available=True):
        self._picks = list(picks or [])
        self._multi = multi
        self._available = available
        self.pick_calls = []
        self.multi_calls = []

    def available(self):
        return self._available

    def pick(self, items, prompt="Select", header=None, query=None):
        items = [str(item) for item in items]
        self.pick_calls.append((prompt, items))
        if not self._picks:
            return items[0]
        wanted = self._picks.pop(0)
        if wanted is None:
            raise SelectionCancelled()
        if callable(wanted):
            return wanted(items)
        for item in items:
            if item.startswith(wanted):
                return item
        raise AssertionError("no item starts with {!r} in {!r}".format(wanted, items))

    def pick_multi(self, items, prompt="Select", header=None, query=None):
        items = [str(item) for item in items]
        self.multi_calls.append((prompt, items))
        if self._multi is None:
            return []
        if callable(self._multi):
            return self._multi(items)
        return list(self._multi)


class CatalogAndSourceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cache = DiscoveryCache(directory=self._tmp.name)
        self.help_text = fixture("adb-37.0.1-help.txt")
        self.runner = ScriptRunner({
            ("version",): HelpResult(0, VERSION_TEXT),
            ("--help",): HelpResult(0, self.help_text),
        })

    def tearDown(self):
        self._tmp.cleanup()

    def test_parse_version_output(self):
        version = parse_version_output(VERSION_TEXT)
        self.assertEqual(version.version, "1.0.41")
        self.assertEqual(version.platform_tools, "37.0.1-15733141")
        self.assertEqual(version.installed_as, "/opt/bin/adb")

    def test_catalog_discovers_commands_and_help_flag(self):
        discovery = AdbCapabilityDiscovery(
            runner=self.runner, cache=self.cache
        )
        catalog = discovery.catalog(refresh=True)
        self.assertGreaterEqual(len(catalog.commands), 35)
        self.assertIn("install", [command.name for command in catalog.commands])
        install = catalog.find("install")
        self.assertTrue(install.help_available)
        self.assertEqual(install.classification(), "fully discovered")

    def test_catalog_uses_cache_on_second_run(self):
        discovery = AdbCapabilityDiscovery(
            runner=self.runner, cache=self.cache
        )
        first = discovery.catalog(refresh=True)
        help_calls = [call for call in self.runner.calls if call[0] == ("--help",)]
        self.assertEqual(len(help_calls), 1)

        quiet = ScriptRunner({
            ("version",): HelpResult(0, VERSION_TEXT),
        })
        second_discovery = AdbCapabilityDiscovery(
            runner=quiet, cache=self.cache
        )
        second = second_discovery.catalog()
        self.assertEqual(len(second.commands), len(first.commands))
        self.assertEqual(quiet.calls, [(("version",), 4.0)])

        third_discovery = AdbCapabilityDiscovery(
            runner=quiet, cache=self.cache
        )
        third_discovery.catalog(refresh=True)
        self.assertIn(("--help",), [call[0] for call in quiet.calls])

    def test_top_level_help_falls_back_to_adb_help(self):
        runner = ScriptRunner({
            ("version",): HelpResult(0, VERSION_TEXT),
            ("help",): HelpResult(0, self.help_text),
        })
        discovery = AdbCapabilityDiscovery(runner=runner, cache=self.cache)
        catalog = discovery.catalog(refresh=True)
        self.assertIn("install", [command.name for command in catalog.commands])

    def test_top_level_help_handles_no_output(self):
        runner = ScriptRunner({
            ("version",): HelpResult(0, VERSION_TEXT),
        })
        discovery = AdbCapabilityDiscovery(runner=runner, cache=self.cache)
        catalog = discovery.catalog(refresh=True)
        self.assertEqual(catalog.commands, [])
        self.assertTrue(any("no usable text" in note for note in catalog.notes))

    def test_command_help_skips_destructive_commands(self):
        discovery = AdbCapabilityDiscovery(
            runner=self.runner, cache=self.cache
        )
        self.assertIsNone(discovery.command_help(["uninstall"]))
        self.assertIsNone(discovery.command_help(["keygen"]))
        self.assertIsNone(discovery.command_help(["bugreport"]))
        self.assertEqual(self.runner.calls, [])
        self.runner.responses[("devices", "--help")] = HelpResult(
            0, "adb devices [-l]\n    list devices\n"
        )
        text = discovery.command_help(["devices"])
        self.assertIn("list devices", text)
        self.assertIn(("devices", "--help"), [call[0] for call in self.runner.calls])

    def test_enrich_command_merges_probed_help_and_persists(self):
        probe_help = (
            "Logcat commands:\n"
            "  logcat [-v] [--pid PID]\n"
            "    show device log\n"
            "    -v: verbose output\n"
            "    --pid PID: filter by pid\n"
        )
        runner = ScriptRunner({
            ("version",): HelpResult(0, VERSION_TEXT),
            ("--help",): HelpResult(0, self.help_text),
            ("logcat", "--help"): HelpResult(0, probe_help),
        })
        discovery = AdbCapabilityDiscovery(runner=runner, cache=self.cache)
        catalog = discovery.catalog(refresh=True)
        logcat = catalog.find("logcat")
        self.assertEqual(logcat.options, [])
        enriched = discovery.enrich_command(logcat)
        self.assertTrue(enriched.option("--pid"))
        self.assertTrue(enriched.option("--pid").takes_value)
        self.assertIn("command-help", enriched.source)
        # The enriched catalog is saved and loaded next time.
        reloaded = DiscoveryCache(directory=self._tmp.name).load(
            discovery._last_key
        )
        self.assertTrue(reloaded.find("logcat").option("--pid"))

    def test_enrich_records_unavailable_and_does_not_probe_twice(self):
        runner = ScriptRunner({
            ("version",): HelpResult(0, VERSION_TEXT),
            ("--help",): HelpResult(0, self.help_text),
        })
        discovery = AdbCapabilityDiscovery(runner=runner, cache=self.cache)
        catalog = discovery.catalog(refresh=True)
        logcat = catalog.find("logcat")
        discovery.enrich_command(logcat)
        self.assertIn("command-specific help unavailable", logcat.notes)
        calls_before = len(runner.calls)
        discovery.enrich_command(logcat)
        self.assertEqual(len(runner.calls), calls_before)
        discovery.enrich_command(logcat, force=True)
        self.assertGreater(len(runner.calls), calls_before)

    def test_probe_unknown_command_returns_none(self):
        discovery = AdbCapabilityDiscovery(
            runner=self.runner, cache=self.cache
        )
        self.assertIsNone(discovery.probe_command("does-not-exist"))

    def test_cache_key_changes_with_binary_and_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = os.path.join(tmp, "adb")
            with open(binary, "w") as handle:
                handle.write("one")
            v1 = parse_version_output(VERSION_TEXT)
            key1 = cache_key(binary, v1)
            with open(binary, "a") as handle:
                handle.write("more")
            key2 = cache_key(binary, v1)
            self.assertNotEqual(key1, key2)
            other = parse_version_output(
                VERSION_TEXT.replace("37.0.1-15733141", "36.0.0-1")
            )
            self.assertNotEqual(cache_key(binary, v1), cache_key(binary, other))

    def test_model_round_trip_preserves_new_fields(self):
        option = Option(
            ("-z", "--algorithm"), description="compress",
            takes_value=True, value_name="ALGORITHM", choices=("lz4",),
            repeatable=True, exclusion_group="alt1", allow_custom=True,
        )
        command = CommandMetadata(
            name="push", description="copy", options=[option],
            positionals=[Positional("LOCAL", multiple=True)],
            help_available=True,
        )
        catalog = Catalog(commands=[command], adb_version="1.0.41")
        data = json.loads(json.dumps(catalog.to_dict()))
        restored = Catalog.from_dict(data).commands[0]
        option2 = restored.options[0]
        self.assertEqual(option2.names, ("-z", "--algorithm"))
        self.assertTrue(option2.repeatable)
        self.assertEqual(option2.exclusion_group, "alt1")
        self.assertTrue(option2.allow_custom)
        self.assertEqual(restored.positionals[0].multiple, True)
        self.assertEqual(restored.classification(), "fully discovered")

    def test_corrupt_cache_and_schema_mismatch_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = DiscoveryCache(directory=tmp)
            catalog = Catalog(
                commands=[CommandMetadata(name="devices")],
                adb_version="1.0.41",
            )
            self.assertTrue(cache.save("key", catalog))
            self.assertIsNotNone(cache.load("key"))
            self.assertIsNone(cache.load("other-key"))

            with open(cache.path, "w") as handle:
                handle.write("{not json")
            self.assertIsNone(cache.load("key"))

            with open(cache.path, "w") as handle:
                json.dump({
                    "schema": SCHEMA_VERSION + 1,
                    "key": "key",
                    "catalog": catalog.to_dict(),
                }, handle)
            self.assertIsNone(cache.load("key"))

    def test_subprocess_help_runner_timeout(self):
        runner = SubprocessHelpRunner(sys.executable, timeout=0.2)
        result = runner.run(["-c", "import time; time.sleep(5)"])
        self.assertTrue(result.timed_out)
        self.assertEqual(result.code, 124)

    def test_adb_client_timeout_and_process_timeout(self):
        result = run_process(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            timeout=0.2,
        )
        self.assertEqual(result.returncode, 124)
        self.assertIn("timed out", result.stderr)

        client = AdbClient(
            executable=sys.executable, runner=run_process,
            which=lambda name: sys.executable,
        )
        result = client.run(
            ["-c", "import time; time.sleep(5)"],
            timeout=0.2, check=False,
        )
        self.assertEqual(result.returncode, 124)


class DeviceDiscoveryTests(unittest.TestCase):
    def test_device_side_discovery(self):
        pm_help = fixture("pm-help-device.txt")
        runner = ScriptRunner({
            ("-s", "S", "shell", "ls", "/system/bin"):
                HelpResult(0, "pm\nsettings\nls\n"),
            ("-s", "S", "shell", "cmd", "-l"):
                HelpResult(0, "activity package window\n"),
            ("-s", "S", "shell", "dumpsys", "-l"):
                HelpResult(0, "Currently running services:\n  battery\n  window\n"),
            ("-s", "S", "shell", "pm", "help"):
                HelpResult(0, pm_help),
            ("-s", "S", "shell", "mystery", "-h"):
                HelpResult(
                    0,
                    "Mystery commands:\n"
                    "  alpha [-q]\n"
                    "    do alpha\n",
                ),
        })
        discovery = DeviceDiscovery(
            executable="adb", serial="S", runner=runner
        )
        self.assertEqual(discovery.shell_tools(), ["ls", "pm", "settings"])
        self.assertEqual(discovery.services(), ["activity", "package", "window"])
        self.assertEqual(discovery.dumpsys_services(), ["battery", "window"])

        children = discovery.children(["pm"])
        self.assertIn("clear", [child.name for child in children])
        self.assertIn("install", [child.name for child in children])

        # A destructive tool's help is never probed.
        before = len(runner.calls)
        self.assertEqual(discovery.children(["pm", "clear"]), [])
        self.assertEqual(len(runner.calls), before)

        # The -h fallback is used when help and --help are unavailable.
        mystery = discovery.children(["mystery"])
        self.assertEqual([child.name for child in mystery], ["alpha"])


class BuilderAndSafetyTests(unittest.TestCase):
    def test_builder_preserves_spaces_quotes_and_order(self):
        builder = CommandBuilder(["push"])
        builder.add_value("my folder/a 'quoted' file.txt")
        builder.add_value("/sdcard/a b.txt")
        self.assertEqual(
            builder.build(),
            ["push", "my folder/a 'quoted' file.txt", "/sdcard/a b.txt"],
        )

    def test_builder_value_starting_with_hyphen(self):
        long_option = Option(("--name",), takes_value=True)
        short_option = Option(("-z",), takes_value=True)
        builder = CommandBuilder(["cmd"])
        builder.add_flag(long_option, "-strange")
        builder.add_flag(short_option, "-also")
        self.assertEqual(
            builder.build(),
            ["cmd", "--name=-strange", "-z", "-also"],
        )

    def test_builder_repeated_option(self):
        option = Option(("--package",), takes_value=True, repeatable=True)
        builder = CommandBuilder(["cmd"])
        builder.add_flag(option, "a")
        builder.add_flag(option, "b")
        self.assertEqual(
            builder.build(),
            ["cmd", "--package", "a", "--package", "b"],
        )

    def test_builder_optional_value_flag_alone(self):
        option = Option(
            ("--rollback",), takes_value=True, value_optional=True,
        )
        builder = CommandBuilder(["cmd"])
        builder.add_flag(option, None)
        self.assertEqual(builder.build(), ["cmd", "--rollback"])

    def test_builder_rejects_bad_values(self):
        boolean = Option(("--force",))
        value = Option(("--name",), takes_value=True)
        with self.assertRaises(UsageError):
            CommandBuilder(["cmd"]).add_flag(boolean, "x")
        with self.assertRaises(UsageError):
            CommandBuilder(["cmd"]).add_flag(value, "")
        with self.assertRaises(UsageError):
            CommandBuilder(["cmd"]).add_value("")

    def test_risk_classification(self):
        self.assertFalse(is_destructive(["devices"]))
        self.assertFalse(is_destructive(["shell", "getprop", "ro.product.model"]))
        self.assertFalse(is_destructive(["shell", "pm", "list", "packages"]))
        self.assertFalse(is_destructive(
            ["shell", "cmd", "package", "list", "packages"]
        ))
        self.assertFalse(is_destructive(["shell", "settings", "get"]))
        self.assertTrue(is_destructive(["uninstall", "com.a"]))
        self.assertTrue(is_destructive(["sideload", "ota.zip"]))
        self.assertTrue(is_destructive(["reboot"]))
        self.assertTrue(is_destructive(["tcpip", "5555"]))
        self.assertTrue(is_destructive(["shell", "pm", "clear", "com.a"]))
        self.assertTrue(is_destructive(
            ["shell", "cmd", "package", "uninstall", "com.a"]
        ))
        self.assertTrue(is_destructive(
            ["shell", "settings", "put", "global", "x", "1"]
        ))
        self.assertTrue(is_destructive(["shell", "rm", "-rf", "/x"]))
        risk = assess(["shell", "pm", "clear", "com.a"])
        self.assertIn("clears all app data", risk.reason)

    def test_command_formatting_quotes_spaces(self):
        command = format_command(["install", "my app.apk"], serial="S 1")
        self.assertIn("-s 'S 1'", command)
        self.assertIn("'my app.apk'", command)
        array = json.loads(format_array(["install", "my app.apk"], serial="S1"))
        self.assertEqual(
            array, ["adb", "-s", "S1", "install", "my app.apk"]
        )


class ValueResolverTests(unittest.TestCase):
    def test_fixed_choices_use_picker(self):
        ui = RecordingUI(picks=["lz4"])
        resolver = ValueResolver(ui=ui, ask=lambda p: "", out=lambda m: None)
        option = Option(
            ("-z",), takes_value=True, value_name="ALGORITHM",
            choices=("any", "lz4", "zstd"),
        )
        self.assertEqual(resolver.for_option(option), "lz4")
        self.assertEqual(ui.pick_calls[0][0], "Select ALGORITHM")

    def test_mixed_choices_allow_custom_text(self):
        ui = RecordingUI(picks=[CUSTOM_CHOICE])
        answers = iter(["42"])
        resolver = ValueResolver(
            ui=ui, ask=lambda p: next(answers), out=lambda m: None
        )
        option = Option(
            ("--user",), takes_value=True, value_name="USER_ID|all|current",
            choices=("all", "current"), allow_custom=True,
        )
        self.assertEqual(resolver.for_option(option), "42")

    def test_optional_value_can_be_skipped(self):
        ui = RecordingUI(picks=[SKIP_CHOICE])
        resolver = ValueResolver(ui=ui, ask=lambda p: "", out=lambda m: None)
        option = Option(
            ("--rollback",), takes_value=True, value_name="0/1/2",
            choices=("0", "1", "2"), value_optional=True,
        )
        self.assertIsNone(resolver.for_option(option, optional_skip=True))

    def test_numeric_value_is_validated(self):
        answers = iter(["abc", "42"])
        output = []
        ui = RecordingUI()
        resolver = ValueResolver(
            ui=ui, ask=lambda p: next(answers), out=output.append
        )
        positional = Positional("PORT")
        self.assertEqual(resolver.for_positional(positional), "42")
        self.assertTrue(any("whole number" in line for line in output))

    def test_package_picker_and_fallback(self):
        ui = RecordingUI(picks=["com.b"])
        resolver = ValueResolver(
            ui=ui, packages=lambda: ["com.a", "com.b"],
            ask=lambda p: "", out=lambda m: None,
            command_name="uninstall",
        )
        self.assertEqual(
            resolver.for_positional(Positional("PACKAGE")), "com.b"
        )

        def broken():
            raise AdbError("device offline")

        output = []
        resolver2 = ValueResolver(
            ui=ui, packages=broken, ask=lambda p: "typed.pkg",
            out=output.append, command_name="uninstall",
        )
        self.assertEqual(
            resolver2.for_positional(Positional("PACKAGE")), "typed.pkg"
        )
        self.assertTrue(any("Could not list packages" in line for line in output))

    def test_install_package_is_a_host_file_path(self):
        answers = []
        ui = RecordingUI()
        resolver = ValueResolver(
            ui=ui, ask=lambda p: (answers.append(p), "my app.apk")[1],
            out=lambda m: None, command_name="install",
        )
        self.assertEqual(
            resolver.for_positional(Positional("PACKAGE")), "my app.apk"
        )
        self.assertIn("file path on this computer", answers[0])

    def test_device_side_path_is_remote(self):
        answers = []
        resolver = ValueResolver(
            ui=RecordingUI(), ask=lambda p: (answers.append(p), "/data/x")[1],
            out=lambda m: None, command_name="shell install",
            device_side=True,
        )
        self.assertEqual(
            resolver.for_positional(Positional("PATH")), "/data/x"
        )
        self.assertIn("path on device", answers[0])

    def test_device_picker_and_missing_abi_fallback(self):
        ui = RecordingUI(picks=["emulator-5554"])
        resolver = ValueResolver(
            ui=ui, devices=lambda: ["emulator-5554", "R58"],
            ask=lambda p: "", out=lambda m: None,
        )
        self.assertEqual(
            resolver.for_positional(Positional("SERIAL")), "emulator-5554"
        )
        ui2 = RecordingUI()
        resolver2 = ValueResolver(
            ui=ui2, abis=lambda: [], ask=lambda p: "x86_64",
            out=lambda m: None,
        )
        self.assertEqual(
            resolver2.for_positional(Positional("ABI")), "x86_64"
        )
        self.assertEqual(ui2.pick_calls, [])

    def test_text_ui_numbered_pick_and_multi(self):
        output = []
        answers = iter(["x", "2"])
        ui = TextUI(input_fn=lambda p: next(answers), out=output.append)
        self.assertEqual(
            ui.pick(["a", "b", "c"], prompt="Pick", header="Header"), "b"
        )
        self.assertIn("1) a", output)
        self.assertTrue(any("Invalid choice" in line for line in output))
        self.assertEqual(ui.pick(["only"]), "only")

        multi_answers = iter(["1,3"])
        ui2 = TextUI(
            input_fn=lambda p: next(multi_answers),
            out=lambda m: None,
        )
        self.assertEqual(
            ui2.pick_multi(["a", "b", "c"]), ["a", "c"]
        )
        multi_answers = iter(["1-2"])
        ui3 = TextUI(
            input_fn=lambda p: next(multi_answers),
            out=lambda m: None,
        )
        self.assertEqual(ui3.pick_multi(["a", "b", "c"]), ["a", "b"])
        ui4 = TextUI(input_fn=lambda p: "", out=lambda m: None)
        self.assertEqual(ui4.pick_multi(["a", "b"]), [])
        with self.assertRaises(SelectionCancelled):
            TextUI(input_fn=lambda p: "q", out=lambda m: None).pick(
                ["a", "b"]
            )
        def eof(prompt):
            raise EOFError()

        with self.assertRaises(SelectionCancelled):
            TextUI(input_fn=eof, out=lambda m: None).pick(["a", "b"])

    def test_picker_cancel_is_not_swallowed(self):
        ui = RecordingUI(picks=[None])
        resolver = ValueResolver(
            ui=ui, packages=lambda: ["com.a", "com.b"],
            ask=lambda p: "should-not-be-used", out=lambda m: None,
            command_name="uninstall",
        )
        with self.assertRaises(SelectionCancelled):
            resolver.for_positional(Positional("PACKAGE"))


class PrompterTests(unittest.TestCase):
    def test_flags_keep_help_order_even_if_selected_in_reverse(self):
        command = CommandMetadata(
            name="install",
            options=[
                Option(("-r",), description="replace"),
                Option(("-d",), description="downgrade"),
            ],
        )
        command.options[0].description = "replace"
        ui = RecordingUI(multi=lambda items: list(reversed(items)))
        resolver = ValueResolver(ui=ui, out=lambda m: None)
        argv = Prompter(ui, resolver, out=lambda m: None).configure(command)
        self.assertEqual(argv, ["install", "-r", "-d"])

    def test_mutually_exclusive_options_raise(self):
        command = CommandMetadata(
            name="job",
            options=[
                Option(("--enable",), exclusion_group="alt1"),
                Option(("--disable",), exclusion_group="alt1"),
            ],
        )
        ui = RecordingUI(multi=lambda items: list(items))
        resolver = ValueResolver(ui=ui, out=lambda m: None)
        with self.assertRaises(UsageError) as ctx:
            Prompter(ui, resolver, out=lambda m: None).configure(command)
        self.assertIn("mutually exclusive", str(ctx.exception.message))

    def test_options_values_and_positionals_build_safe_array(self):
        command = CommandMetadata(
            name="push",
            options=[
                Option(("--sync",), description="sync"),
                Option(
                    ("-z",), description="compress", takes_value=True,
                    value_name="ALGORITHM", choices=("lz4", "zstd"),
                ),
            ],
            positionals=[
                Positional("LOCAL", multiple=True),
                Positional("REMOTE"),
            ],
        )
        ui = RecordingUI(
            picks=["lz4"], multi=lambda items: list(items),
        )
        answers = iter(["my file one.txt", "my file two.txt", "", "/sdcard dir/"])
        out = []
        resolver = ValueResolver(
            ui=ui, ask=lambda p: next(answers), out=out.append
        )
        argv = Prompter(ui, resolver, out=out.append).configure(command)
        self.assertEqual(argv, [
            "push", "--sync", "-z", "lz4",
            "my file one.txt", "my file two.txt", "/sdcard dir/",
        ])

    def test_repeated_option_prompts_until_empty(self):
        command = CommandMetadata(
            name="dexopt",
            options=[
                Option(
                    ("--package",), takes_value=True,
                    value_name="PACKAGE_NAME", repeatable=True,
                ),
            ],
        )
        answers = iter(["pkg.one", "pkg.two", ""])
        ui = RecordingUI(multi=lambda items: list(items))
        resolver = ValueResolver(
            ui=ui, ask=lambda p: next(answers), out=lambda m: None
        )
        argv = Prompter(ui, resolver, out=lambda m: None).configure(command)
        self.assertEqual(argv, [
            "dexopt", "--package", "pkg.one", "--package", "pkg.two",
        ])

    def test_child_command_selection(self):
        child = CommandMetadata(name="list", description="list things")
        other = CommandMetadata(name="path", description="show path")
        parent = CommandMetadata(name="pm", children=[child, other])
        ui = RecordingUI(picks=["list"])
        resolver = ValueResolver(ui=ui, out=lambda m: None)
        argv = Prompter(ui, resolver, out=lambda m: None).configure(parent)
        self.assertEqual(argv, ["pm", "list"])
        self.assertEqual(ui.pick_calls[-1][0], "Select pm")

    def test_single_child_command_is_selected_without_picker(self):
        child = CommandMetadata(name="list", description="list things")
        parent = CommandMetadata(name="pm", children=[child])
        ui = RecordingUI()
        resolver = ValueResolver(ui=ui, out=lambda m: None)
        argv = Prompter(ui, resolver, out=lambda m: None).configure(parent)
        self.assertEqual(argv, ["pm", "list"])
        self.assertEqual(ui.pick_calls, [])

    def test_configure_with_base_for_nested_commands(self):
        leaf = CommandMetadata(
            name="clear",
            positionals=[Positional("PACKAGE")],
        )
        ui = RecordingUI(picks=[lambda items: "com.example.one"])
        resolver = ValueResolver(
            ui=ui, packages=lambda: ["com.example.one"],
            out=lambda m: None, command_name="shell clear",
            device_side=True,
        )
        argv = Prompter(ui, resolver, out=lambda m: None).configure(
            leaf, base=["shell", "pm"]
        )
        self.assertEqual(argv, ["shell", "pm", "clear", "com.example.one"])


class FakeAdb:
    def __init__(self, packages=None, returncode=0):
        self.executable = "adb"
        self.packages = packages
        self.returncode = returncode
        self.calls = []

    def run(self, args, serial=None, check=True, binary=False, capture=True,
            timeout=None):
        self.calls.append({
            "args": list(args), "serial": serial, "check": check,
            "capture": capture,
        })
        if self.packages is not None and args[:4] == [
            "shell", "pm", "list", "packages"
        ]:
            data = "".join(
                "package:{}\n".format(name) for name in self.packages
            )
            return RunResult(0, data, "")
        return RunResult(self.returncode, "ok\n", "")

    def devices(self):
        return []


class FakeContext:
    def __init__(self, ui=None, adb=None, catalog=None, serial="S1",
                 device_override=None, dry_run=False, assume_yes=False):
        self.ui = ui or RecordingUI()
        self.adb = adb or FakeAdb()
        self.catalog_obj = catalog or Catalog()
        self.serial = serial
        self.device_override = device_override
        self.dry_run = dry_run
        self.assume_yes = assume_yes
        self.discovery = None
        self.outputs = []
        self.resolve_calls = 0

    def out(self, message=""):
        self.outputs.append(str(message))

    def catalog(self, refresh=False):
        return self.catalog_obj

    def enrich(self, command):
        return command

    def resolve_device(self, explicit=None):
        self.resolve_calls += 1
        if explicit:
            return explicit
        if self.device_override:
            return self.device_override
        if self.serial is None:
            raise AdbError("No devices connected.")
        return self.serial


class UiSelectionTests(unittest.TestCase):
    def test_missing_fzf_uses_text_ui_in_tty(self):
        class UnavailableFzf:
            def available(self):
                return False

        sentinel = object()
        captured = {}

        def handler(ctx, args):
            captured["ui"] = ctx.ui
            return 0

        args = SimpleNamespace(
            no_fzf=False, copy=False, dry_run=False, device=None,
            handler=handler,
        )
        with mock.patch.object(cli, "FzfUI", UnavailableFzf), \
                mock.patch.object(cli, "TextUI", lambda: sentinel), \
                mock.patch.object(cli.sys.stdin, "isatty", return_value=True):
            code = cli._execute(args)
        self.assertEqual(code, 0)
        self.assertIs(captured["ui"], sentinel)

    def test_no_fzf_flag_uses_non_interactive_ui(self):
        captured = {}

        def handler(ctx, args):
            captured["ui"] = ctx.ui
            return 0

        args = SimpleNamespace(
            no_fzf=True, copy=False, dry_run=False, device=None,
            handler=handler,
        )
        with mock.patch.object(cli.sys.stdin, "isatty", return_value=True):
            code = cli._execute(args)
        self.assertEqual(code, 0)
        self.assertEqual(
            captured["ui"].__class__.__name__, "NonInteractiveUI"
        )

    def test_dry_run_wraps_adb_client(self):
        captured = {}

        def handler(ctx, args):
            captured["adb"] = ctx.adb
            return 0

        args = SimpleNamespace(
            no_fzf=True, copy=True, dry_run=True, device=None,
            handler=handler,
        )
        with mock.patch.object(cli.sys.stdin, "isatty", return_value=False):
            code = cli._execute(args)
        self.assertEqual(code, 0)
        self.assertEqual(captured["adb"].__class__.__name__, "DryRunAdb")


class ExecuteTests(unittest.TestCase):
    def test_dry_run_prints_exact_array_and_does_not_execute(self):
        ctx = FakeContext(device_override="S1")
        code = explore_cmd.execute(
            ctx, ["shell", "getprop", "ro.product.model"], dry_run=True
        )
        self.assertEqual(code, 0)
        self.assertEqual(ctx.adb.calls, [])
        array_lines = [
            line for line in ctx.outputs
            if line.startswith("Argument array: ")
        ]
        self.assertEqual(len(array_lines), 1)
        array = json.loads(array_lines[0].split(": ", 1)[1])
        self.assertEqual(
            array, ["adb", "-s", "S1", "shell", "getprop", "ro.product.model"]
        )

    def test_executes_with_spaces_and_propagates_exit_code(self):
        ctx = FakeContext(adb=FakeAdb(returncode=7), device_override="S1")
        code = explore_cmd.execute(
            ctx, ["push", "my file.txt", "/sdcard/a b.txt"]
        )
        self.assertEqual(code, 7)
        self.assertEqual(ctx.adb.calls[-1]["args"], [
            "push", "my file.txt", "/sdcard/a b.txt",
        ])
        self.assertEqual(ctx.adb.calls[-1]["serial"], "S1")
        self.assertFalse(ctx.adb.calls[-1]["capture"])
        self.assertFalse(ctx.adb.calls[-1]["check"])

    def test_destructive_requires_confirmation_interactive(self):
        for answer, expected_code, expected_runs in (
            ("n", 1, 0), ("yes", 0, 1), ("", 1, 0),
        ):
            ctx = FakeContext(ui=RecordingUI(available=True), serial="S1")
            code = explore_cmd.execute(
                ctx, ["uninstall", "com.example"], ask=lambda prompt: answer
            )
            self.assertEqual(code, expected_code)
            self.assertEqual(len(ctx.adb.calls), expected_runs)
            self.assertTrue(any("Warning:" in line for line in ctx.outputs))

    def test_destructive_eof_cancels(self):
        ctx = FakeContext(ui=RecordingUI(available=True), serial="S1")

        def eof(prompt):
            raise EOFError()

        code = explore_cmd.execute(
            ctx, ["shell", "pm", "clear", "com.a"], ask=eof
        )
        self.assertEqual(code, 1)
        self.assertEqual(ctx.adb.calls, [])

    def test_destructive_noninteractive_requires_yes(self):
        ctx = FakeContext(ui=RecordingUI(available=False), serial="S1")
        with mock.patch.object(
            explore_cmd.sys, "stdin", SimpleNamespace(isatty=lambda: False)
        ):
            with self.assertRaises(UsageError) as raised:
                explore_cmd.execute(ctx, ["uninstall", "com.a"])
            self.assertIn("--yes", raised.exception.hint)
            ctx.assume_yes = True
            code = explore_cmd.execute(
                ctx, ["uninstall", "com.a"], assume_yes=True
            )
        self.assertEqual(code, 0)
        self.assertEqual(len(ctx.adb.calls), 1)

    def test_unknown_fallback_does_not_resolve_device(self):
        ctx = FakeContext(serial=None)
        code = explore_cmd.execute(
            ctx, ["frobnicate", "--unknown", "arg with space"],
            auto_device=False,
        )
        self.assertEqual(code, 0)
        self.assertEqual(ctx.resolve_calls, 0)
        self.assertEqual(ctx.adb.calls[-1]["args"], [
            "frobnicate", "--unknown", "arg with space",
        ])
        self.assertIsNone(ctx.adb.calls[-1]["serial"])


class ExploreFlowTests(unittest.TestCase):
    def test_complete_command_runs_without_prompting(self):
        catalog = Catalog(commands=[
            CommandMetadata(name="install", options=[Option(("-r",))]),
        ])
        ui = RecordingUI()
        ctx = FakeContext(ui=ui, catalog=catalog)
        args = SimpleNamespace(
            tokens=["install", "-r", "my app.apk"],
            interactive=False, nested=False,
        )
        code = explore_cmd._explore(ctx, args)
        self.assertEqual(code, 0)
        self.assertEqual(ui.pick_calls, [])
        self.assertEqual(ui.multi_calls, [])
        self.assertEqual(ctx.adb.calls[-1]["args"], [
            "install", "-r", "my app.apk",
        ])

    def test_unknown_command_uses_raw_passthrough(self):
        ctx = FakeContext(serial=None)
        args = SimpleNamespace(
            tokens=["brandnew", "--weird", "value"],
            interactive=False, nested=False,
        )
        code = explore_cmd._explore(ctx, args)
        self.assertEqual(code, 0)
        self.assertEqual(ctx.resolve_calls, 0)
        self.assertEqual(ctx.adb.calls[-1]["args"], [
            "brandnew", "--weird", "value",
        ])

    def test_interactive_command_builds_arguments(self):
        command = CommandMetadata(
            name="install",
            options=[
                Option(("-r",), description="replace"),
                Option(("-g",), description="grant"),
            ],
            positionals=[Positional("PACKAGE")],
        )
        catalog = Catalog(commands=[command])
        ui = RecordingUI(multi=lambda items: [items[0]])
        ctx = FakeContext(ui=ui, catalog=catalog)
        args = SimpleNamespace(
            tokens=["install"], interactive=True, nested=False,
        )
        with mock.patch("builtins.input", return_value="my app.apk"):
            code = explore_cmd._explore(ctx, args)
        self.assertEqual(code, 0)
        self.assertEqual(ctx.adb.calls[-1]["args"], [
            "install", "-r", "my app.apk",
        ])
        self.assertTrue(ui.multi_calls)

    def test_complex_command_asks_for_free_form_arguments(self):
        catalog = Catalog(commands=[
            CommandMetadata(name="wait-for", complex=True),
        ])
        ui = RecordingUI(available=True)
        ctx = FakeContext(ui=ui, catalog=catalog)
        args = SimpleNamespace(
            tokens=["wait-for"], interactive=True, nested=False,
        )
        with mock.patch("builtins.input", return_value="device"):
            code = explore_cmd._explore(ctx, args)
        self.assertEqual(code, 0)
        self.assertEqual(ctx.adb.calls[-1]["args"], ["wait-for", "device"])

    def test_command_without_options_runs_without_picker(self):
        catalog = Catalog(commands=[CommandMetadata(name="jdwp")])
        ui = RecordingUI()
        ctx = FakeContext(ui=ui, catalog=catalog)
        args = SimpleNamespace(
            tokens=["jdwp"], interactive=True, nested=False,
        )
        code = explore_cmd._explore(ctx, args)
        self.assertEqual(code, 0)
        self.assertEqual(ui.pick_calls, [])
        self.assertEqual(ui.multi_calls, [])
        self.assertEqual(ctx.adb.calls[-1]["args"], ["jdwp"])

    def test_nested_shell_recursion_uses_device_discovery(self):
        clear = CommandMetadata(
            name="clear",
            description="clear app data",
            source="device-help",
            positionals=[Positional("PACKAGE")],
        )

        class FakeDeviceDiscovery:
            def __init__(self, executable="adb", serial=None, **kwargs):
                self.serial = serial

            def shell_tools(self):
                return ["pm", "settings"]

            def children(self, chain):
                if chain == ["pm"]:
                    return [clear]
                return []

        catalog = Catalog(commands=[CommandMetadata(name="shell")])
        ui = RecordingUI(picks=["pm", "clear", "com.example.one"])
        adb = FakeAdb(packages=["com.example.one"])
        ctx = FakeContext(ui=ui, adb=adb, catalog=catalog)
        ctx.assume_yes = True
        args = SimpleNamespace(
            tokens=["shell"], interactive=True, nested=True,
        )
        with mock.patch.object(
            explore_cmd, "DeviceDiscovery", FakeDeviceDiscovery
        ):
            code = explore_cmd._explore(ctx, args)
        self.assertEqual(code, 0)
        self.assertEqual(adb.calls[-1]["args"], [
            "shell", "pm", "clear", "com.example.one",
        ])
        self.assertIn("pm", ui.pick_calls[0][1])
        self.assertIn("Select pm subcommand", ui.pick_calls[1][0])


if __name__ == "__main__":
    unittest.main()
