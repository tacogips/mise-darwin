"""Opt-in relocation of desktop development data under ~/.builds."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import directory_storage
from .command import run

STORES = ("mise", "rustup", "xcode")


def locations(home: Path) -> dict[str, tuple[Path, Path]]:
    builds = home / ".builds"
    return {
        "mise": (home / ".local/share/mise/installs", builds / "mise/installs"),
        "rustup": (home / ".rustup/toolchains", builds / "rustup/toolchains"),
        "xcode": (
            home / "Library/Developer/Xcode/iOS DeviceSupport",
            builds / "xcode/iOS DeviceSupport",
        ),
    }


def _require_defaults(store: str, home: Path, source: Path) -> None:
    if store == "mise":
        data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share") / "mise"
        data = Path(os.environ.get("MISE_DATA_DIR") or data)
        installs = Path(os.environ.get("MISE_INSTALLS_DIR") or data / "installs")
        install_store = Path(os.environ.get("MISE_INSTALL_STORE_DIR") or installs)
        if any(path.expanduser().absolute() != source for path in (installs, install_store)):
            raise RuntimeError("mise storage overrides the default layout; see README.md")
    elif store == "rustup":
        root = Path(os.environ.get("RUSTUP_HOME") or source.parent)
        if root.expanduser().absolute() != source.parent:
            raise RuntimeError("RUSTUP_HOME overrides the default layout; see README.md")


def _require_idle(store: str, source: Path) -> None:
    if store == "xcode":
        pattern = "Xcode|xcodebuild|lldb|lldb-rpc-server|debugserver"
        processes = run(
            ["/usr/bin/pgrep", "-u", str(os.getuid()), "-x", pattern],
            capture=True, check=False,
        )
        if processes.returncode == 0:
            raise RuntimeError(f"quit Xcode and stop debugging before moving {source}")
        if processes.returncode != 1:
            raise RuntimeError(f"could not check running processes: {processes.stderr.strip()}")

    files = run(["/usr/sbin/lsof", "-nP", "-Fpn"], capture=True, check=False)
    if files.returncode not in {0, 1} or not files.stdout:
        raise RuntimeError(f"could not inspect open files: {files.stderr.strip()}")
    pid = ""
    source_path = str(source.resolve())
    for line in files.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("n") and pid != str(os.getpid()):
            path = line[1:]
            if path == source_path or path.startswith(source_path + "/"):
                raise RuntimeError(f"process {pid} is using {path}; exit it before migrating")


def ensure_spotlight_excluded(home: Path) -> bool:
    """Place .metadata_never_index in ~/.builds when the directory is mounted.

    Prevents Spotlight (mds_stores) from indexing high-churn build artifacts
    under ~/.builds while leaving FSEvents logging untouched.
    """
    builds = home / ".builds"
    if not builds.is_dir():
        return False
    marker = builds / ".metadata_never_index"
    if marker.exists():
        return False
    marker.touch(exist_ok=True)
    return True


def setup(home: Path, store: str, *, migrate: bool, dry_run: bool) -> bool:
    source, destination = locations(home)[store]
    try:
        _require_defaults(store, home, source)
    except RuntimeError as error:
        print(f"warning: {store}: {error}", file=sys.stderr)
        return False
    return directory_storage.setup_directory(
        home, source, destination,
        label=store,
        require_idle=lambda: _require_idle(store, source),
        migrate=True,
        dry_run=dry_run or not migrate,
    )
