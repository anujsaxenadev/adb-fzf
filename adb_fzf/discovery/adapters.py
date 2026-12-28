"""Specialized value providers for the generic prompt.

Generic discovery cannot know what a value means. These adapters cover
only cases where a picker is clearly better than typing: installed
packages, connected devices, device ABIs and documented value lists.
Everything else falls back to a plain text prompt, so an unknown value
is never blocked.

Specialized controls are used only when the live context provides the
data (for example a connected device answers the package query). When
that context is unavailable, the adapter asks for text instead of
guessing.
"""

from ..errors import (
    AdbFzfError,
    SelectionCancelled,
    SelectionError,
    UsageError,
)

PACKAGE_NAMES = {"PACKAGE", "PACKAGES", "PKG", "APP", "APPS"}
DEVICE_NAMES = {"SERIAL", "DEVICE"}
ABI_NAMES = {"ABI", "ABI_NAME"}
FILE_COMMANDS = {
    "install", "install-multiple", "install-multi-package", "sideload",
}
FILE_NAMES = {
    "PATH", "LOCAL", "APK", "APKS", "FILE", "OTAPACKAGE", "OUTPUT",
    "DEST", "DIRECTORY", "DIR",
}
NUMERIC_NAMES = {
    "PORT", "PID", "UID", "USER_ID", "BYTES", "SIZE", "MILLIS",
    "TIMEOUT", "SECONDS", "COUNT", "VERSION_CODE", "VERSIONCODE",
}
REMOTE_PATH_COMMANDS = {"pull"}
LOCAL_TARGET_COMMANDS = {"push"}
DEFAULT_ALGORITHMS = ("any", "none", "brotli", "lz4", "zstd")

CUSTOM_CHOICE = "(type a value)"
SKIP_CHOICE = "(skip)"


class ValueResolver:
    def __init__(self, ui, ask=None, out=print, packages=None, devices=None,
                 abis=None, command_name="", interactive=False,
                 device_side=False):
        self.ui = ui
        self._ask = ask if ask is not None else (lambda prompt: input(prompt))
        self._out = out
        self._packages = packages or (lambda: [])
        self._devices = devices or (lambda: [])
        self._abis = abis or (lambda: [])
        self.command_name = command_name
        self.interactive = interactive
        self.device_side = bool(device_side)

    # -- helpers -----------------------------------------------------------

    def _ask_text(self, prompt):
        try:
            return self._ask(prompt)
        except EOFError:
            raise SelectionCancelled()

    def _pick(self, prompt, values):
        try:
            return self.ui.pick(values, prompt=prompt)
        except (SelectionError, AdbFzfError) as error:
            if isinstance(error, SelectionCancelled):
                raise
            self._out("Picker unavailable ({}). Type the value.".format(error))
            return None

    def _ask_number(self, label, optional_skip=False):
        suffix = " [empty to skip]" if optional_skip else ""
        while True:
            answer = self._ask_text("{} (number){}: ".format(label, suffix))
            if answer is None:
                return ""
            answer = str(answer).strip()
            if answer == "" and optional_skip:
                return ""
            if answer.isdigit():
                return answer
            self._out("Enter a whole number.")

    # -- pickers -----------------------------------------------------------

    def _choice_value(self, choices, label, optional_skip=False,
                      allow_custom=False):
        values = [str(choice) for choice in choices]
        if allow_custom:
            values.append(CUSTOM_CHOICE)
        if optional_skip:
            values.append(SKIP_CHOICE)
        if not values:
            return self._ask_text("{}: ".format(label))
        selected = self.ui.pick(values, prompt="Select {}".format(label))
        if selected == SKIP_CHOICE:
            return ""
        if selected == CUSTOM_CHOICE:
            return self._ask_text("{}: ".format(label))
        return selected

    def _package_value(self, optional_skip=False):
        try:
            names = self._packages()
        except Exception as error:  # device errors must not block input
            self._out("Could not list packages ({}). Type the name.".format(error))
            names = []
        if not names:
            suffix = " [empty to skip]" if optional_skip else ""
            return self._ask_text("PACKAGE{}: ".format(suffix))
        values = sorted(set(names))
        if optional_skip:
            values = values + [SKIP_CHOICE]
        selected = self.ui.pick(values, prompt="Select package")
        if selected == SKIP_CHOICE:
            return ""
        return selected

    def _device_value(self, optional_skip=False):
        try:
            serials = self._devices()
        except Exception:
            serials = []
        values = [str(value) for value in serials if str(value).strip()]
        if not values:
            suffix = " [empty to skip]" if optional_skip else ""
            return self._ask_text("SERIAL{}: ".format(suffix))
        if optional_skip:
            values = values + [SKIP_CHOICE]
        selected = self.ui.pick(values, prompt="Select device")
        if selected == SKIP_CHOICE:
            return ""
        return selected

    def _abi_value(self, optional_skip=False):
        try:
            values = [str(value) for value in self._abis() if str(value).strip()]
        except Exception:
            values = []
        if not values:
            suffix = " [empty to skip]" if optional_skip else ""
            return self._ask_text("ABI{}: ".format(suffix))
        if optional_skip:
            values = values + [SKIP_CHOICE]
        return self.ui.pick(values, prompt="Select ABI")

    # -- public API --------------------------------------------------------

    def for_option(self, option, optional_skip=False):
        value_name = (option.value_name or "").upper()
        label = value_name or option.name
        if option.choices:
            value = self._choice_value(
                option.choices, label, optional_skip=optional_skip,
                allow_custom=option.allow_custom,
            )
            if value == "" and optional_skip:
                return None
            return value
        if value_name in ABI_NAMES:
            value = self._abi_value(optional_skip=optional_skip)
            if value == "" and optional_skip:
                return None
            return value
        if value_name in {"ALGORITHM"}:
            return self._choice_value(
                DEFAULT_ALGORITHMS, "ALGORITHM", optional_skip=optional_skip
            )
        if value_name in DEVICE_NAMES:
            value = self._device_value(optional_skip=optional_skip)
            if value == "" and optional_skip:
                return None
            return value
        if value_name in NUMERIC_NAMES:
            value = self._ask_number(label, optional_skip=optional_skip)
            if value == "" and optional_skip:
                return None
            return value
        suffix = " [empty to use flag alone]" if optional_skip else ""
        value = self._ask_text("{} {}{}: ".format(option.name, label, suffix))
        if value is None or (str(value) == "" and optional_skip):
            return None
        return str(value)

    def for_positional(self, positional, optional_skip=False):
        name = (positional.name or "ARG").upper()
        suffix = " [empty to skip]" if optional_skip else ""
        if positional.choices:
            return self._choice_value(
                positional.choices, name, optional_skip=optional_skip
            )
        if name in DEVICE_NAMES:
            value = self._device_value(optional_skip=optional_skip)
            return value or (None if optional_skip else "")
        if name in PACKAGE_NAMES:
            if (not self.device_side
                    and self.command_name in FILE_COMMANDS):
                return self._ask_path(name, optional_skip, file_kind=True)
            value = self._package_value(optional_skip=optional_skip)
            return value or (None if optional_skip else "")
        if name in FILE_NAMES:
            is_remote = self.device_side or (
                self.command_name in REMOTE_PATH_COMMANDS
                and name in ("REMOTE", "PATH")
            )
            is_directory = name in ("DIR", "DIRECTORY")
            return self._ask_path(
                name, optional_skip, directory=is_directory,
                remote=is_remote,
            )
        if name in NUMERIC_NAMES:
            value = self._ask_number(name, optional_skip=optional_skip)
            return value or (None if optional_skip else "")
        if name in ABI_NAMES:
            value = self._abi_value(optional_skip=optional_skip)
            return value or (None if optional_skip else "")
        value = self._ask_text("{}{}: ".format(name, suffix))
        if value is None:
            return None
        value = str(value)
        if value == "" and optional_skip:
            return None
        return value

    def _ask_path(self, name, optional_skip=False, directory=False,
                  remote=False, file_kind=False):
        suffix = " [empty to skip]" if optional_skip else ""
        if remote:
            label = "{} (path on device)".format(name)
        elif directory:
            label = "{} (directory path)".format(name)
        elif file_kind or name in FILE_NAMES:
            label = "{} (file path on this computer)".format(name)
        else:
            label = name
        value = self._ask_text("{}{}: ".format(label, suffix))
        if value is None:
            return None
        value = str(value)
        if value == "" and optional_skip:
            return None
        return value


def require_value(value, label):
    if value is None or str(value) == "":
        raise UsageError("{} is required.".format(label))
    return str(value)
