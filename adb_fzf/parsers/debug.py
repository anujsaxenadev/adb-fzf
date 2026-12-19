"""Parsers for debugging output: PID and foreground activity."""

import re

_ACTIVITY_PATTERNS = (
    r"mResumedActivity[^\n]*?([A-Za-z][\w.]*/[\w.$]+)",
    r"topResumedActivity[^\n]*?([A-Za-z][\w.]*/[\w.$]+)",
    r"mFocusedApp[^\n]*?([A-Za-z][\w.]*/[\w.$]+)",
    r"mCurrentFocus[^\n]*?([A-Za-z][\w.]*/[\w.$]+)",
)


def parse_pid(output):
    """Parse `pidof <package>` output. Return the first numeric PID or None."""
    parts = output.split()
    if parts and parts[0].isdigit():
        return parts[0]
    return None


def parse_foreground_activity(output):
    """Extract 'package/activity' from dumpsys activity or window output."""
    for pattern in _ACTIVITY_PATTERNS:
        match = re.search(pattern, output)
        if match:
            return match.group(1)
    return None
