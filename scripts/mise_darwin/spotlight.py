"""Manage the desktop user's Spotlight keyboard shortcuts."""

from __future__ import annotations

import plistlib
import sys
from typing import cast

from .command import run

DEFAULTS = "/usr/bin/defaults"
DOMAIN = "com.apple.symbolichotkeys"
KEY = "AppleSymbolicHotKeys"
# Show Spotlight search and Show Finder search window.
SHORTCUT_IDS = ("64", "65")
ACTIVATE_SETTINGS = (
    "/System/Library/PrivateFrameworks/SystemAdministration.framework/Resources/activateSettings"
)


def enabled_shortcuts() -> dict[str, dict[str, object]]:
    result = run([DEFAULTS, "export", DOMAIN, "-"], capture=True)
    preferences = cast(dict[str, object], plistlib.loads(result.stdout.encode("utf-8")))
    shortcuts = cast(dict[str, dict[str, object]], preferences.get(KEY, {}))
    return {
        shortcut_id: entry
        for shortcut_id in SHORTCUT_IDS
        if (entry := shortcuts.get(shortcut_id, {})).get("enabled", True)
    }


def disable_shortcuts() -> None:
    changes = enabled_shortcuts()
    if not changes:
        return

    command = [DEFAULTS, "write", DOMAIN, KEY, "-dict-add"]
    for shortcut_id, entry in changes.items():
        value = plistlib.dumps({**entry, "enabled": False}).decode("utf-8")
        command.extend([shortcut_id, value])
    run(command)
    result = run([ACTIVATE_SETTINGS, "-u"], capture=True, check=False)
    if result.returncode:
        print(
            "warning: log out and back in to activate the Spotlight shortcut changes",
            file=sys.stderr,
        )
