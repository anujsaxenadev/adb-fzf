import io
import os
import tempfile
import unittest

from adb_fzf.context import AppContext
from adb_fzf.errors import AdbError, SelectionCancelled, SelectionError
from adb_fzf.parsers.devices import Device
from adb_fzf.state import StateStore


class FakeAdb:
    def __init__(self, devices):
        self._devices = devices

    def devices(self):
        return list(self._devices)


class FakeUi:
    def __init__(self, selection=None, error=None):
        self.selection = selection
        self.error = error
        self.items = None

    def pick(self, items, prompt="Select", header=None, query=None):
        self.items = list(items)
        if self.error:
            raise self.error
        return self.selection


class StateStoreTests(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nested", "state.json")
            store = StateStore(path)
            self.assertIsNone(store.get_active_device())
            store.set_active_device("emulator-5554")
            self.assertEqual(StateStore(path).get_active_device(), "emulator-5554")

    def test_corrupt_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            with open(path, "w") as handle:
                handle.write("not json")
            store = StateStore(path)
            self.assertIsNone(store.get_active_device())
            store.set_active_device("ABC")
            self.assertEqual(store.get_active_device(), "ABC")

    def test_clear_active_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            store = StateStore(path)
            store.set_active_device("ABC")
            store.clear_active_device()
            self.assertIsNone(store.get_active_device())


class ContextDeviceResolutionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.state = StateStore(os.path.join(self._tmp.name, "state.json"))

    def tearDown(self):
        self._tmp.cleanup()

    def _ctx(self, devices, ui=None, serials=None):
        ctx = AppContext(FakeAdb(devices), ui or FakeUi(), self.state, stdout=io.StringIO())
        return ctx

    def test_explicit_device_wins(self):
        ctx = self._ctx([Device("A", "device"), Device("B", "device")])
        self.assertEqual(ctx.resolve_device("B"), "B")

    def test_override_from_device_flag(self):
        ctx = self._ctx([Device("A", "device"), Device("B", "device")])
        ctx.device_override = "A"
        self.assertEqual(ctx.resolve_device(), "A")

    def test_no_devices_raises(self):
        ctx = self._ctx([])
        with self.assertRaises(AdbError) as err:
            ctx.resolve_device()
        self.assertIn("No devices", err.exception.message)

    def test_only_offline_raises(self):
        ctx = self._ctx([Device("A", "offline")])
        with self.assertRaises(AdbError) as err:
            ctx.resolve_device()
        self.assertIn("online", err.exception.message)

    def test_single_online_device_is_used(self):
        ctx = self._ctx([Device("A", "device")])
        self.assertEqual(ctx.resolve_device(), "A")
        self.assertEqual(self.state.get_active_device(), "A")

    def test_saved_active_device_is_used(self):
        self.state.set_active_device("B")
        ctx = self._ctx([Device("A", "device"), Device("B", "device")])
        self.assertEqual(ctx.resolve_device(), "B")

    def test_offline_saved_device_falls_back_to_picker(self):
        self.state.set_active_device("OFF")
        ui = FakeUi(selection="B (device)")
        ctx = self._ctx([Device("A", "device"), Device("B", "device"), Device("OFF", "offline")], ui=ui)
        self.assertEqual(ctx.resolve_device(), "B")
        self.assertEqual(ui.items, ["A (device)", "B (device)"])
        self.assertEqual(self.state.get_active_device(), "B")

    def test_multiple_devices_use_picker(self):
        ui = FakeUi(selection="B (device)")
        ctx = self._ctx([Device("A", "device"), Device("B", "device")], ui=ui)
        self.assertEqual(ctx.resolve_device(), "B")
        self.assertEqual(self.state.get_active_device(), "B")

    def test_picker_cancel_propagates(self):
        ui = FakeUi(error=SelectionCancelled())
        ctx = self._ctx([Device("A", "device"), Device("B", "device")], ui=ui)
        with self.assertRaises(SelectionCancelled):
            ctx.resolve_device()

    def test_picker_error_propagates(self):
        ui = FakeUi(error=SelectionError("disabled"))
        ctx = self._ctx([Device("A", "device"), Device("B", "device")], ui=ui)
        with self.assertRaises(SelectionError):
            ctx.resolve_device()

    def test_output_is_buffered_for_copy(self):
        out = io.StringIO()
        ctx = AppContext(FakeAdb([]), FakeUi(), self.state, stdout=out)
        ctx.out("line one")
        ctx.out("line two")
        self.assertEqual(out.getvalue(), "line one\nline two\n")
        self.assertEqual(ctx._buffer, ["line one", "line two"])


if __name__ == "__main__":
    unittest.main()
