"""Same-volume directory relocation with a link at the original path."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

def is_linked(source: Path, destination: Path) -> bool:
    return (
        source.is_symlink()
        and Path(os.path.abspath(source.parent / source.readlink())) == destination
        and destination.is_dir()
        and not destination.is_symlink()
    )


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
        # Preserve both directories if the application recreated the original path.
        try:
            source.mkdir(mode=0o700)
            destination.rename(source)
        except OSError as error:
            raise RuntimeError(
                f"could not restore {source}; moved data is at {destination}"
            ) from error
        raise


def setup_directory(
    home: Path,
    source: Path,
    destination: Path,
    *,
    label: str,
    require_idle: Callable[[], None],
    migrate: bool,
    dry_run: bool,
) -> bool:
    try:
        if is_linked(source, destination):
            print(f"already linked {source} -> {destination}")
            return True
        if source.is_symlink() or (source.exists() and not source.is_dir()):
            raise RuntimeError(f"unexpected or unavailable storage at {source}; check {destination}")
        if source.parent.resolve() != home.resolve() / source.parent.relative_to(home):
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
                raise RuntimeError("existing directory; pass --migrate to move it")
            if destination.exists():
                raise RuntimeError(f"both {source} and {destination} exist; preserve both stores")
            if source.stat().st_dev != parent.stat().st_dev:
                raise RuntimeError("migration requires the same volume; see README.md for SSD migration")
            if not dry_run:
                require_idle()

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
        print(f"warning: {label}: {error}", file=sys.stderr)
        return False
