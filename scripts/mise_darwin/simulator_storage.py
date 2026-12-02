"""Keep the per-user CoreSimulator device set under ~/.builds."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .command import run


def locations(home: Path) -> tuple[Path, Path]:
    return (
        home / "Library/Developer/CoreSimulator/Devices",
        home / ".builds/ios-simulator/Devices",
    )


def is_linked(source: Path, destination: Path) -> bool:
    return (
        source.is_symlink()
        and Path(os.path.abspath(source.parent / source.readlink())) == destination
        and destination.is_dir()
        and not destination.is_symlink()
    )


def _require_idle() -> None:
    result = run(
        [
            "/usr/bin/pgrep", "-u", str(os.getuid()), "-x",
            "Xcode|xcodebuild|Simulator|DeviceHub|launchd_sim",
        ],
        capture=True,
        check=False,
    )
    if result.returncode == 0:
        raise RuntimeError("quit Xcode and Simulator and shut down booted devices before moving storage")
    if result.returncode != 1:
        raise RuntimeError(f"could not check whether Simulator is idle: {result.stderr.strip()}")


def _link(source: Path, destination: Path) -> None:
    try:
        source.symlink_to(destination, target_is_directory=True)
    except FileExistsError:
        if not is_linked(source, destination):
            raise


def _move_and_link(source: Path, destination: Path) -> None:
    # Reserve the exact name before renaming so an existing store is never replaced.
    destination.mkdir(mode=0o700)
    try:
        source.rename(destination)
    except BaseException:
        destination.rmdir()
        raise

    try:
        _link(source, destination)
    except BaseException:
        # If CoreSimulator recreated Devices, preserve both directories.
        try:
            source.mkdir(mode=0o700)
            destination.rename(source)
        except OSError as error:
            raise RuntimeError(
                f"could not restore {source}; moved data is at {destination}"
            ) from error
        raise


def setup(home: Path, *, migrate: bool = False, dry_run: bool = False) -> bool:
    source, destination = locations(home)
    try:
        if is_linked(source, destination):
            print(f"already linked {source} -> {destination}")
            return True
        if source.is_symlink() or (source.exists() and not source.is_dir()):
            raise RuntimeError(f"unexpected or unavailable storage at {source}; check {destination}")
        if source.parent.resolve() != home.resolve() / "Library/Developer/CoreSimulator":
            raise RuntimeError(f"unexpected storage parent at {source.parent}")

        parent = destination.parent
        while not parent.exists() and not parent.is_symlink():
            parent = parent.parent
        if not parent.is_dir():
            raise RuntimeError(f"{parent} is unavailable; check the storage volume")
        resolved_source = source.resolve()
        resolved_destination = destination.resolve()
        if resolved_destination.is_relative_to(resolved_source) or resolved_source.is_relative_to(
            resolved_destination
        ):
            raise RuntimeError(f"storage paths overlap: {source} and {destination}")
        if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
            raise RuntimeError(f"unexpected storage at {destination}")

        moving = source.is_dir()
        if moving:
            if not migrate:
                raise RuntimeError("existing device set; run mise run ios-simulator:setup -- --migrate")
            if destination.exists():
                raise RuntimeError(f"both {source} and {destination} exist; preserve both stores")
            if source.stat().st_dev != parent.stat().st_dev:
                raise RuntimeError("migration requires the same volume; see README.md for SSD migration")
            if not dry_run:
                _require_idle()

        if dry_run:
            if moving:
                print(f"would move {source} to {destination}")
            print(f"would link {source} -> {destination}")
            return True

        if moving:
            destination.parent.mkdir(parents=True, exist_ok=True)
            _move_and_link(source, destination)
            print(f"moved {source} to {destination}")
        else:
            destination.mkdir(mode=0o700, parents=True, exist_ok=True)
            source.parent.mkdir(parents=True, exist_ok=True)
            _link(source, destination)
        print(f"linked {source} -> {destination}")
        return True
    except (OSError, RuntimeError) as error:
        print(f"warning: Simulator storage: {error}", file=sys.stderr)
        return False
