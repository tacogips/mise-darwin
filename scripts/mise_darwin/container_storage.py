"""Keep Colima storage under the relocatable builds directory."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Storage:
    runtime: str
    source: Path
    destination: Path

    def linked(self) -> bool:
        return self.source.is_symlink() and (
            Path(os.path.abspath(self.source.parent / self.source.readlink()))
            == self.destination
        )

    def problem(self) -> str | None:
        if self.linked():
            if self.destination.is_dir():
                return None
            return f"{self.destination} is unavailable; check the storage volume"
        if self.source.exists() or self.source.is_symlink():
            return f"existing storage at {self.source}; see README.md for migration to {self.destination}"
        if self.destination.parent.is_symlink() and not self.destination.parent.is_dir():
            return f"{self.destination.parent} is unavailable; check the storage volume"
        if self.destination.resolve().is_relative_to(self.source.resolve()):
            return f"{self.destination} resolves inside {self.source}"
        if self.destination.is_symlink() and not self.destination.is_dir():
            return f"{self.destination} is unavailable; check the storage volume"
        if self.destination.exists() and not self.destination.is_dir():
            return f"{self.destination} is not an accessible directory"
        return None


def location(home: Path) -> Storage:
    root = home / ".builds/containers"
    legacy_colima = home / ".colima"
    # Colima prefers an existing ~/.colima over the configured XDG location.
    # Preserve even a dangling link so setup never falls back to another store.
    colima = (
        legacy_colima
        if legacy_colima.exists() or legacy_colima.is_symlink()
        else home / ".config/colima"
    )
    return Storage("Docker (Colima)", colima, root / "docker")


def setup(home: Path, *, dry_run: bool = False) -> bool:
    storage = location(home)
    try:
        problem = storage.problem()
        if problem is None and not storage.linked():
            if not dry_run:
                storage.destination.mkdir(mode=0o700, parents=True, exist_ok=True)
                storage.source.parent.mkdir(parents=True, exist_ok=True)
                try:
                    storage.source.symlink_to(storage.destination, target_is_directory=True)
                except FileExistsError:
                    # A concurrent setup may have created the same link.
                    if not storage.linked() or not storage.destination.is_dir():
                        raise
            action = "would link" if dry_run else "linked"
            print(f"{action} {storage.source} -> {storage.destination}")
    except (OSError, RuntimeError) as error:
        problem = str(error)
    if problem is not None:
        print(f"warning: {storage.runtime}: {problem}", file=sys.stderr)
        return False
    return True
