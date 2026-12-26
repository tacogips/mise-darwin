"""Converge the Homebrew Tailscale system service and its SSH preference."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import cast

from .command import run

BREW = "/opt/homebrew/bin/brew"
CLI = "/opt/homebrew/bin/tailscale"
DAEMON = "/opt/homebrew/opt/tailscale/bin/tailscaled"
APP = Path("/Applications/Tailscale.app")
CLI_MARKER = "# Managed by mise-darwin: Tailscale desktop CLI."
SERVICE_LABELS = ("homebrew.mxcl.tailscale", "sh.brew.tailscale")
# An explicit service user keeps Homebrew from taking ownership of the keg.
START_SERVICE = ("sudo", BREW, "services", "start", "tailscale", "--sudo-service-user=root")
SETUP_TASK = "mise -E macos-arm64 -E desktop run tailscale:setup"
LOGIN_COMMAND = f"sudo {CLI} up --ssh"


def _loaded(domain: str) -> bool:
    return any(
        run(["launchctl", "print", f"{domain}/{label}"], quiet=True, check=False).returncode == 0
        for label in SERVICE_LABELS
    )


def retire_launcher(home: Path, *, dry_run: bool) -> None:
    launcher = home / ".local/bin/tailscale"
    if launcher.is_symlink() or not launcher.is_file():
        return
    with launcher.open("rb") as stream:
        first_line = stream.readline(4096)
        marker = stream.readline(4096).rstrip(b"\r\n")
    if not first_line.startswith(b"#!") or marker != CLI_MARKER.encode():
        return

    backup = launcher.with_name(f"{launcher.name}.mise-darwin-backup")
    if dry_run:
        print(f"would back up the retired Tailscale app launcher to {backup}")
        return
    try:
        backup.hardlink_to(launcher)
    except FileExistsError:
        if backup.is_symlink() or not backup.samefile(launcher):
            raise RuntimeError(f"refusing to overwrite Tailscale launcher backup: {backup}") from None
    launcher.unlink()
    print(f"backed up the retired Tailscale app launcher to {backup}")


def _cli_value(key: str, *arguments: str) -> object:
    result = run([CLI, *arguments], capture=True, check=False)
    if result.returncode == 0:
        try:
            output: object = json.loads(result.stdout)
            if isinstance(output, dict):
                return cast(dict[str, object], output).get(key)
        except json.JSONDecodeError:
            pass
    return None


def _backend_state() -> object:
    return _cli_value("BackendState", "status", "--json", "--peers=false")


def _ssh_enabled() -> object:
    return _cli_value("RunSSH", "debug", "prefs")


def _conflict(home: Path) -> str | None:
    if (
        APP.exists()
        or (home / "Applications/Tailscale.app").exists()
        or run([BREW, "list", "--cask", "tailscale-app"], quiet=True, check=False).returncode == 0
    ):
        return "remove the existing Tailscale GUI app and reboot before starting tailscaled"
    if _loaded(f"gui/{os.getuid()}") or _loaded(f"user/{os.getuid()}"):
        return "stop the existing user-level Tailscale service with brew services stop tailscale"
    return None


def ssh_problem(home: Path) -> str | None:
    if conflict := _conflict(home):
        return conflict
    if not _loaded("system"):
        return f"Tailscale system service is unloaded. Run {SETUP_TASK}"
    if _backend_state() != "Running":
        return f"Tailscale is offline. For initial sign-in, run {LOGIN_COMMAND}"
    if _ssh_enabled() is not True:
        return f"Tailscale SSH is disabled or unreadable. Run {SETUP_TASK}"
    return None


def apply(*, dry_run: bool = False) -> None:
    home = Path.home()
    if conflict := _conflict(home):
        print(f"warning: Tailscale setup deferred. First {conflict}, then run {SETUP_TASK}")
        return
    retire_launcher(home, dry_run=dry_run)

    if not Path(DAEMON).is_file():
        if dry_run:
            print("would install brew:tailscale")
        else:
            run(["mise", "-E", "macos-arm64", "-E", "desktop", "bootstrap", "packages",
                 "apply", "--yes", "brew:tailscale"])

    if dry_run:
        if not _loaded("system"):
            print(f"would run {' '.join(START_SERVICE)}")
        print(f"would enable Tailscale SSH if connected. For initial sign-in, run {LOGIN_COMMAND}")
        return

    if not _loaded("system"):
        run(START_SERVICE)

    # launchctl can return before the daemon has opened its local API socket.
    state = _backend_state()
    for _ in range(10):
        if state not in (None, "NoState", "Starting"):
            break
        time.sleep(0.5)
        state = _backend_state()

    if state == "Running":
        if _ssh_enabled() is not True:
            run(["sudo", CLI, "set", "--ssh"])
    elif state == "NeedsLogin":
        print(f"Tailscale: sign in and enable SSH with {LOGIN_COMMAND}")
    elif state == "Stopped":
        print(f"Tailscale: reconnect with sudo {CLI} up, then rerun {SETUP_TASK}")
    else:
        print(f"warning: Tailscale is not connected ({state or 'daemon unavailable'}). "
              f"Check tailscale status, then rerun {SETUP_TASK}")
