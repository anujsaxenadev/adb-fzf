#!/usr/bin/env bash
# Compatibility wrapper for the old adb-fzf.sh usage.
# It forwards all arguments to `adb-fzf raw`, which keeps the old
# device-picking behavior for raw adb commands.
set -e
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/adb-fzf" raw "$@"
