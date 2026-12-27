# adb-fzf

![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen)
![Tests](https://img.shields.io/badge/tests-131%20passing-brightgreen)
![Version](https://img.shields.io/badge/version-1.0.0-blue)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)

![adb-fzf](fzf.jpg)

An interactive, all-in-one ADB helper CLI with fuzzy finding.
It keeps the original `adb-fzf.sh` device-picking behavior and adds device management, app lifecycle, debugging, live screen mirroring, media, file, and utility commands.

It uses only the Python 3 standard library. There are no heavy runtime dependencies.

## Requirements

- Python 3.8 or newer
- `adb` from [Android platform-tools](https://developer.android.com/tools/releases/platform-tools)
- `fzf` for interactive pickers (optional when you pass values as arguments)
- For `mirror`: `ffplay` from [FFmpeg](https://ffmpeg.org/), or another video player passed with `--player`. A macOS `ffplay` binary is bundled in this repo as a fallback.

If `adb`, `fzf`, or the mirror player is missing, the tool stops with a clear error and a hint.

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

Then run `adb-fzf` from any folder. The script finds its package through the symlink, so the repo can stay where it is.

Make sure `adb` is on your `PATH` and install `fzf` for interactive pickers (for example `brew install fzf` or `apt install fzf`).

The old `adb-fzf.sh` still works as a wrapper for raw adb commands. Use `adb-fzf mirror` for the old ADBMirror behavior.

## Usage

```bash
adb-fzf                 # zero-argument interactive menu
adb-fzf --help
adb-fzf <command> --help
```

### Zero-argument interactive mode

Run `adb-fzf` with no arguments to open an `fzf` menu that lists all commands: `device`, `app`, `debug`, `file`, `util`, `mirror`, and `raw`. Pick a command, then pick an action. If the action needs a value (a device serial, a package name, a state, and so on), the tool asks for it, or shows an `fzf` picker for fixed choices. The chosen command then runs as if you typed it.

Fallbacks when a menu cannot be shown:

- If `fzf` is not installed, the tool prints a numbered menu and asks for a number.
- If `--no-fzf` is passed or stdin is not a terminal, the tool prints `--help` and exits with code 0.

### Quick-start cheatsheet

| Task | Command |
| --- | --- |
| Open command menu | `adb-fzf` |
| List devices | `adb-fzf device list` |
| Pick active device | `adb-fzf device pick` |
| Device specs | `adb-fzf device info` |
| Connect over Wi-Fi | `adb-fzf device connect 192.168.1.20` |
| List third-party apps | `adb-fzf app list --user` |
| Clear app data | `adb-fzf app clear com.example.app` |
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

When several devices are connected and `-s` is not given, `raw` opens the `fzf` device picker first. This is the same behavior as the old script.

### Non-interactive use

In scripts, stdin is not a terminal, so pickers are disabled. Pass values as arguments or use `--device`:

```bash
adb-fzf --no-fzf --device emulator-5554 app clear com.example.app
adb-fzf --device emulator-5554 debug activity
```

## Project structure

```text
adb-fzf                     # executable entry point
adb-fzf.sh                  # compatibility wrapper for raw adb args
ffplay                      # bundled macOS ffplay fallback for mirroring
adb_fzf/
  cli.py                    # CLI layer: argparse, wiring, error reporting
  menu.py                   # default interactive menu (fzf or numbered)
  context.py                # command context and device resolution
  builders.py               # pure adb/shell command builders
  errors.py                 # user-facing error types with exit codes
  state.py                  # saved active device (JSON)
  adapters/
    process.py              # subprocess wrapper
    adb.py                  # ADB execution adapter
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
    devices.py              # device management
    apps.py                 # app lifecycle
    debug.py                # debugging and media
    mirror.py               # live screen mirroring
    files.py                # file push/pull
    utils.py                # toggles and clipboard
    raw.py                  # raw adb passthrough
tests/                      # unit and CLI integration tests
```

Each module has one job: adapters run processes, parsers turn text into data, builders create argument lists, commands handle user intent, and `cli.py` connects them.

## Tests

```bash
python3 -m unittest discover -s tests -v
```
