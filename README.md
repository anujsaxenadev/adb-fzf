# adb-fzf

![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen)
![Tests](https://img.shields.io/badge/tests-passing-brightgreen)
![Version](https://img.shields.io/badge/version-1.0.0-blue)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)

![adb-fzf](fzf.jpg)

An interactive, all-in-one ADB helper CLI with fuzzy finding.

`adb-fzf` is now discovery-driven. It reads the help output of the installed
`adb` binary and generates a fuzzy-searchable command interface from what it
finds. A new Platform Tools command or option is usable without editing this
project. The existing `adb-fzf` workflows (`device`, `app`, `debug`, `file`,
`util`, `mirror`, `raw`) and the original `adb-fzf.sh` wrapper still work.

It uses only the Python 3 standard library. There are no heavy runtime
dependencies.

## Requirements

- Python 3.8 or newer (no compatibility change; the code stays on 3.8+)
- `adb` from [Android platform-tools](https://developer.android.com/tools/releases/platform-tools)
- `fzf` for fuzzy interactive pickers (when `fzf` is missing, `adb-fzf`
  falls back to numbered prompts in an interactive terminal; you can also
  pass values as arguments instead)
- For `mirror`: `ffplay` from [FFmpeg](https://ffmpeg.org/), or another video
  player passed with `--player`. A macOS `ffplay` binary is bundled in this
  repo as a fallback.

If `adb`, `fzf`, or the mirror player is missing, the tool stops with a clear
error and a hint.

## Installation

Clone the repo and run the script directly:

```bash
chmod +x adb-fzf
./adb-fzf --help
```

Or add it to your `PATH` with a symlink:

```bash
# system-wide (needs write access to /usr/local/bin)
ln -s "$(pwd)/adb-fzf" /usr/local/bin/adb-fzf

# or per-user, no sudo
mkdir -p ~/.local/bin
ln -s "$(pwd)/adb-fzf" ~/.local/bin/adb-fzf
export PATH="$HOME/.local/bin:$PATH"
```

Then run `adb-fzf` from any folder. The script finds its package through the
symlink, so the repo can stay where it is.

Make sure `adb` is on your `PATH` and install `fzf` for interactive pickers
(for example `brew install fzf` or `apt install fzf`).

The old `adb-fzf.sh` still works as a wrapper for raw adb commands. Use
`adb-fzf mirror` for the old ADBMirror behavior.

## What is new: discovery-driven ADB

`adb-fzf` does not maintain a whitelist of ADB commands or hand-written menus
for individual ADB commands. The installed `adb` binary is the source of truth.

### How discovery works

1. `AdbCapabilityDiscovery` runs `adb version` and `adb --help` (with `adb help`
   as a fallback). It parses commands, groups, global options, short and long
   flags, values, choices, optional values and positional arguments.
2. Help output is tolerant text, not an API. `parse_adb_help` and
   `parse_generic_help` detect sections, indentation, option forms, combined
   short flags, `--name=VALUE`, bracketed values and alternative values.
   Unparsed text is kept as notes; malformed input never raises.
3. Command-specific help (`adb <command> --help` or `-h`) is probed lazily and
   safely with a timeout. Many ADB commands need a device or reject `--help`;
   a failed probe leaves the top-level metadata unchanged and records a note.
   Commands that could change state or write files even when asked for help
   (`keygen`, `bugreport`, destructive commands) are not probed.
4. For `adb shell`, device-side discovery asks the connected device for
   `/system/bin` tools, `cmd -l` services, `dumpsys -l` services, and nested
   tool help (`pm help`, `--help`, `-h`). It recursively offers subcommands
   and their options where the tool documents them.
5. Results are stored in a versioned on-disk cache and reused on later runs.

### Interactive option generation

The generic prompt selects a control from discovered metadata:

| Metadata | Interactive control |
| --- | --- |
| Boolean flag | Multi-select checklist entry |
| Fixed enumerated values | Fuzzy picker |
| Mixed fixed/free value (`USER_ID\|all\|current`) | Picker plus "type a value" |
| File path | Path input (spaces are preserved) |
| Directory path | Directory path input |
| Free-form string | Text input |
| Numeric placeholder (`PORT`, `PID`, `BYTES`, ...) | Validated number input |
| Device serial | Connected-device fuzzy picker |
| Package name | Installed-package fuzzy picker |
| Command or subcommand | Fuzzy selector |

Specialized pickers are used only when the live context provides the data
(for example a connected device answers the package or ABI query). If the
context is unavailable, the prompt asks for text instead of guessing.
Boolean flags, value options, repeated options (documented as repeatable),
optional values and mutually exclusive alternatives shown as `A | B` are
handled explicitly.

### Fallback ladder

Not every ADB command exposes structured help. `adb-fzf` works down this list:

1. Parse command-specific help.
2. Discover nested device help where a tool exposes it.
3. Use a specialized adapter for values the generic prompt cannot know
   (packages, devices, ABIs, algorithms).
4. Ask for free-form arguments when the command syntax is marked partial
   (for example `wait-for[-TRANSPORT]-STATE`) or when a tool has no help.
5. Pass unknown commands and unknown options to `adb` unchanged.

A command is never blocked because its help could not be parsed.

### Safety protections

The discovery executor classifies commands before running them. Destructive
actions include uninstalling, clearing app data, rebooting, sideloading,
flashing, removing files, changing settings, changing transport mode and
similar operations. In interactive mode they print a warning and ask for
confirmation. In a non-interactive script they require `--yes` (`-y`).
Harmless read-only commands such as `devices`, `shell getprop ...`,
`pm list packages` and `dumpsys` do not ask.

`--dry-run` prints the exact command and JSON argument array without running
it or writing local files. This works for `explore`, discovered top-level
commands, legacy workflows and `raw`. Explicit `raw` commands keep their
exact arguments; `raw` does not add confirmation prompts.

The legacy high-level workflows also ask for confirmation in an interactive
terminal for operations such as `app uninstall`, `app clear`, `device mode`
and the utility toggles. `--yes` skips those prompts. Non-interactive scripts
keep the old behavior.

### Cache management

Discovery is cached so repeated runs do not query ADB help again.

- Default path: `$XDG_CACHE_HOME/adb-fzf/discovery.json`, or
  `~/.cache/adb-fzf/discovery.json`.
- Override: `ADB_FZF_CACHE_DIR`.
- The key includes the ADB executable path, file size, modification time,
  reported ADB version and Platform Tools version. Upgrading or replacing
  `adb` invalidates the cache automatically.
- The cache has a schema version. Corrupt files, wrong schemas and mismatched
  keys are ignored and rediscovered.
- Refresh with `adb-fzf discover refresh` or `adb-fzf --refresh-discovery ...`.
- Inspect with `adb-fzf discover cache`.

### Limitations of automatic parsing

- ADB help is human text. Some commands have no option details in
  `adb --help` (for example `logcat` only says `(logcat --help for more)`),
  and `adb <command> --help` often needs a connected device or times out.
  `adb-fzf discover probe logcat` records when command-specific help is not
  available; use `raw` or pass arguments directly if you need those options.
- Complex grammars that cannot be represented by simple flags and positionals
  are marked `partial` and use the free-form fallback. They are not claimed to
  be fully understood.
- Device-side discovery depends on the Android version and on each tool's
  own help. Tools with no help or an unusual format fall back to free-form
  arguments. A connected device is required for device-side discovery.
- Mutually exclusive options are detected when help shows them as
  `A | B`; other hidden relationships between options are not guessed.
- `adb-fzf` never claims 100% coverage when the underlying help does not
  expose enough information.

## Usage

```bash
adb-fzf                         # zero-argument interactive menu
adb-fzf --help
adb-fzf <command> --help
```

### Zero-argument interactive mode

Run `adb-fzf` with no arguments to open a fuzzy menu. Besides the workflow
groups (`device`, `app`, `debug`, `file`, `util`, `mirror`, `explore`,
`discover`, `raw`), the menu lists every command reported by the installed
`adb --help` with its description. Pick a discovered command to open its
generated form.

When `fzf` is not installed, the zero-argument menu falls back to a numbered
menu for the workflows, and interactive discovery forms use numbered prompts.
If `--no-fzf` is passed or stdin is not a terminal, the tool prints `--help`
and exits with code 0.

### Explore any discovered ADB command

```bash
adb-fzf explore                     # fuzzy-search every discovered command
adb-fzf explore install             # generated install options + APK path
adb-fzf explore shell               # pick a device tool, then subcommands
adb-fzf explore -i install -r app.apk   # force the interactive form
adb-fzf explore install -r app.apk  # already complete: run directly
adb-fzf install app.apk             # top-level shortcut for a discovered command
adb-fzf shell getprop ro.product.model
adb-fzf --dry-run explore uninstall com.example.app
```

A discovered command can also be used directly as a top-level command, for
example `adb-fzf install app.apk` or `adb-fzf devices`. Existing adb-fzf
workflow names always take precedence. Unknown command names still produce a
clear argument error; unknown options for a valid command are passed through.

Debug the discovery result itself:

```bash
adb-fzf discover list               # every command found from adb --help
adb-fzf discover show install       # options, positionals, groups, notes
adb-fzf discover probe logcat       # try command-specific help for one command
adb-fzf discover inventory          # coverage table with classifications
adb-fzf discover inventory --json
adb-fzf discover refresh            # ignore the cache and discover again
adb-fzf discover cache              # cache path, schema and age
```

`inventory` reports each command as `fully discovered`, `partially
discovered`, `plain command` (help exists but no options or positionals),
`raw fallback` or `failed`. The report is generated from the installed ADB,
never from a hardcoded list.

### Complete commands do not prompt

If the command is already complete, `adb-fzf` runs it directly:

```bash
adb-fzf explore shell getprop ro.product.model
adb-fzf explore connect 192.168.1.20:5555
adb-fzf explore version
adb-fzf raw shell getprop ro.product.model
```

Use `-i`/`--interactive` with `explore` to request the interactive form even
when arguments are present.

### Quick-start cheatsheet

| Task | Command |
| --- | --- |
| Open command menu | `adb-fzf` |
| Search discovered ADB commands | `adb-fzf explore` |
| Configure `adb install` | `adb-fzf explore install` |
| Discover nested `shell` tools | `adb-fzf explore shell` |
| Show discovery coverage | `adb-fzf discover inventory` |
| List devices | `adb-fzf device list` |
| Pick active device | `adb-fzf device pick` |
| Device specs | `adb-fzf device info` |
| Connect over Wi-Fi | `adb-fzf device connect 192.168.1.20` |
| List third-party apps | `adb-fzf app list --user` |
| Clear app data | `adb-fzf --yes app clear com.example.app` |
| Pull an APK | `adb-fzf app pull-apk com.example.app ./apks` |
| Stream app logcat | `adb-fzf debug logcat com.example.app` |
| Screenshot | `adb-fzf debug screenshot shot.png` |
| Mirror screen live | `adb-fzf mirror` |
| Push a file | `adb-fzf file push ./local.txt` |
| Toggle dark mode | `adb-fzf util dark-mode toggle` |
| Raw adb command | `adb-fzf raw shell getprop ro.product.model` |
| Copy output | `adb-fzf --copy device info` |

### Global options

| Option | Meaning |
| --- | --- |
| `-d, --device SERIAL` | Target this device. Skips the device picker. |
| `--no-fzf` | Disable interactive pickers. Pass values as arguments. |
| `--copy` | Copy the command output to the clipboard. |
| `--dry-run` | Print exact argument arrays for any command; do not execute or write files. |
| `-y, --yes` | Skip the confirmation prompt for destructive commands. |
| `--refresh-discovery` | Ignore the discovery cache and read ADB help again. |
| `--version` | Show the version. |

Target device order: `--device`, `ANDROID_SERIAL`, saved active device, the only online device, then the `fzf` picker.

### Device management

```bash
adb-fzf device list
adb-fzf device pick                        # fuzzy-pick and save the active device
adb-fzf device use emulator-5554
adb-fzf device info                        # OS, API level, IP, resolution
adb-fzf device connect 192.168.1.20        # wireless adb on port 5555
adb-fzf device connect 192.168.1.20 --port 4444
adb-fzf device disconnect 192.168.1.20:5555
adb-fzf device disconnect                  # disconnect all wireless devices
adb-fzf device mode usb                    # back to USB mode
adb-fzf device mode tcp --port 5555        # enable adb over TCP
```

### App lifecycle

Without a package argument, the command fuzzy-picks from installed packages.

```bash
adb-fzf app list --user                    # third-party packages
adb-fzf app list --system                  # system packages
adb-fzf app pick --user
adb-fzf app install app.apk
adb-fzf app uninstall com.example.app
adb-fzf app clear com.example.app          # clear data and cache (pm clear)
adb-fzf app force-stop com.example.app
adb-fzf app restart com.example.app
adb-fzf app permissions com.example.app
adb-fzf app grant com.example.app android.permission.CAMERA
adb-fzf app revoke                         # pick package and permission
adb-fzf app pull-apk com.example.app ./apks
```

### Debugging and media

```bash
adb-fzf debug logcat                       # pick an app, filter logcat by its PID
adb-fzf debug logcat com.example.app
adb-fzf debug screenshot shot.png
adb-fzf debug record demo.mp4 --seconds 15
adb-fzf debug text "hello world"
adb-fzf debug open https://example.com
adb-fzf debug open myapp://home
adb-fzf debug activity                     # current foreground activity
```

Screenshots and recordings are saved in the current directory or at the given path.

### Live screen mirroring

`mirror` replaces the standalone ADBMirror repo. It streams the device screen as H.264 and plays it live:

```bash
adb-fzf mirror                              # use ffplay with a 16m bit rate
adb-fzf --device emulator-5554 mirror       # skip the device picker
adb-fzf mirror --bit-rate 8m                # change the stream quality
adb-fzf mirror --player "mpv --no-cache -"  # use a custom player
```

It runs `adb exec-out screenrecord --bit-rate=16m --output-format=h264 -` and pipes the stream to `ffplay -framerate 120 -probesize 64 -loglevel panic -sync video -`. When several devices are connected, the device picker shows first. Close the player window or press Ctrl+C to stop. The stream goes to the player's stdin as `-` (added for you when missing). The bundled `./ffplay` is a macOS x86_64 binary from FFmpeg and is used only when `ffplay` is not on your `PATH`.

### Files and utilities

```bash
adb-fzf file push ./local.txt
adb-fzf file push ./local.txt /sdcard/Download/local.txt
adb-fzf file pull /sdcard/Download/local.txt ./pulled.txt
adb-fzf util layout-bounds toggle
adb-fzf util animations off
adb-fzf util wifi on                       # on | off | toggle
adb-fzf util airplane toggle               # on | off | toggle
adb-fzf util dark-mode auto                # on | off | auto | toggle
adb-fzf util copy "adb shell pm list packages -3"
adb-fzf --device emulator-5554 app permissions --copy
```

`--copy` copies the output of any command to the system clipboard.

### Raw adb passthrough (legacy behavior)

```bash
adb-fzf raw shell getprop ro.product.model
adb-fzf raw -s emulator-5554 shell ls
./adb-fzf.sh shell pm list packages -3
```

When several devices are connected and `-s` is not given, `raw` opens the
`fzf` device picker first. This is the same behavior as the old script.
Arguments after `raw` are passed to `adb` unchanged.

### Non-interactive use

In scripts, stdin is not a terminal, so pickers are disabled. Pass values as
arguments or use `--device`:

```bash
adb-fzf --no-fzf --device emulator-5554 app clear com.example.app
adb-fzf --device emulator-5554 debug activity
adb-fzf --yes --device emulator-5554 explore uninstall com.example.app
adb-fzf --dry-run --device emulator-5554 explore shell pm clear com.example.app
```

## Project structure

```text
adb-fzf                     # executable entry point
adb-fzf.sh                  # compatibility wrapper for raw adb args
ffplay                      # bundled macOS ffplay fallback for mirroring
adb_fzf/
  cli.py                    # CLI layer: argparse, wiring, error reporting
  menu.py                   # default interactive menu (fzf or numbered)
  context.py                # command context, device resolution, safety prompt
  builders.py               # pure adb/shell command builders for legacy workflows
  errors.py                 # user-facing error types with exit codes
  state.py                  # saved active device (JSON)
  discovery/
    models.py               # typed metadata: Option, Positional, CommandMetadata, Catalog
    parser.py               # tolerant top-level and generic help parsers
    source.py               # ADB capability discovery, version, probing, cache use
    cache.py                # versioned on-disk cache with invalidation
    builder.py              # safe argument-array construction
    prompt.py               # generic metadata -> interactive controls
    adapters.py             # specialized value providers (packages, devices, ABIs)
    device.py               # device-side shell/tool/service discovery
    safety.py               # destructive-command classification and formatting
  adapters/
    process.py              # subprocess wrapper with timeout support
    adb.py                  # ADB execution adapter (single execution boundary)
    fzf.py                  # fzf UI wrapper + non-interactive UI
    clipboard.py            # clipboard adapter (pbcopy, wl-copy, xclip, xsel)
    player.py               # video player command (ffplay or custom)
    stream.py               # pipe a source process into the player
  parsers/
    devices.py              # adb devices
    packages.py             # packages, APK paths, runtime permissions
    device_info.py          # getprop, wm size, IP address
    debug.py                # PID, foreground activity
  commands/
    explore.py              # discovery-driven command form and execution
    discover.py             # inspect/probe/refresh discovery results
    devices.py              # device management
    apps.py                 # app lifecycle
    debug.py                # debugging and media
    mirror.py               # live screen mirroring
    files.py                # file push/pull
    utils.py                # toggles and clipboard
    raw.py                  # raw adb passthrough
tests/                      # unit, CLI and optional real-ADB integration tests
  fixtures/                 # real ADB help output fixtures (31, 37.0.1, pm)
```

Adapters run processes, parsers turn text into data, the discovery package
turns help into metadata, the prompter turns metadata into controls, the
builder creates argument arrays, and `cli.py` connects them.

## Tests

```bash
python3 -m unittest discover -s tests -v
# or
python3 -m pytest -q
```

The suite covers the parser (fixtures from Platform Tools 31 and 37.0.1, pm
help, malformed/empty/Unicode input), cache invalidation and corruption,
capability discovery, command construction, interactive control generation,
safety checks, executors with a fake ADB executable, CLI integration, and
read-only tests against the real installed ADB. Real device tests are skipped
when no online device or emulator is present.
