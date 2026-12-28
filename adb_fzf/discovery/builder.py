"""Safe construction of ADB argument arrays.

The builder never joins arguments into one shell string. Values stay in
their own array element, so spaces, quotes and leading hyphens survive
unchanged. A value that starts with a hyphen uses the ``--flag=value``
form for long options, because ADB would otherwise parse it as a flag.
"""

from ..errors import UsageError


class CommandBuilder:
    def __init__(self, base=()):
        self._args = [str(item) for item in base]

    @property
    def args(self):
        return list(self._args)

    def add_flag(self, option, value=None):
        names = list(option.names)
        flag = names[0]
        if option.takes_value:
            if value is None or value == "":
                if option.value_optional and value is None:
                    self._args.append(flag)
                    return self
                raise UsageError(
                    "Option {} needs a value.".format(flag)
                )
            value = str(value)
            if value.startswith("-") and flag.startswith("--"):
                self._args.append("{}={}".format(flag, value))
            else:
                self._args.extend([flag, value])
        else:
            if value:
                raise UsageError(
                    "Option {} does not take a value.".format(flag)
                )
            self._args.append(flag)
        return self

    def add_value(self, value):
        value = str(value)
        if value == "":
            raise UsageError("Empty values are not allowed.")
        self._args.append(value)
        return self

    def add_values(self, values):
        for value in values:
            self.add_value(value)
        return self

    def build(self):
        return list(self._args)
