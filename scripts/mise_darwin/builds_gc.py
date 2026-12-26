#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# ///
"""Expire generated output under ~/.builds without losing Git work.

Standalone and standard-library only: ~/.local/bin/builds-gc links here.
"""

from __future__ import annotations

import argparse
import fcntl
import fnmatch
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

CONFIG = Path("~/.config/builds-gc/config.toml")
STATE = Path("~/.local/state/builds-gc")
KINDS = ("runs", "cargo", "checkouts")
FAILED_RUN = re.compile(r"run\.[0-9a-f]{16}")
PATH_HASH = re.compile(r"-([0-9a-f]{12}|[0-9a-f]{16})$")
# Raven refuses to start when its links dangle, so their targets always stay.
PAIRED_OUTPUT = "_apalache-out"
OUTPUT_LINKS = {".raven", PAIRED_OUTPUT, ".build", "target", "DerivedData"}
DAY = 86400


@dataclass(frozen=True)
class Store:
    name: str
    kind: str
    idle_days: float
    failed_days: float


@dataclass(frozen=True)
class Config:
    root: Path
    max_total_gib: float
    min_idle_hours: float
    protect: tuple[str, ...]
    stores: tuple[Store, ...]


@dataclass(frozen=True)
class Entry:
    store: Store
    path: Path

    @property
    def retention(self) -> float:
        failed = self.store.kind == "runs" and FAILED_RUN.fullmatch(self.path.name)
        return (self.store.failed_days if failed else self.store.idle_days) * DAY


@dataclass
class Scan:
    newest: float = 0.0
    size: int = 0
    checkouts: list[Path] = field(default_factory=list)
    bare: bool = False
    protected: str = ""


@dataclass(frozen=True)
class Outcome:
    entry: Entry
    action: str  # "delete", "keep", or "error"
    reason: str
    scan: Scan


def load_config(path: Path) -> Config:
    data = tomllib.loads(path.expanduser().read_text(encoding="utf-8"))
    unknown = set(data) - {"root", "max_total_gib", "min_idle_hours", "protect", "stores"}
    if unknown:
        raise ValueError(f"unknown settings in {path}: {', '.join(sorted(unknown))}")
    stores: list[Store] = []
    for name, raw in cast(dict[str, dict[str, object]], data["stores"]).items():
        extra = set(raw) - {"kind", "idle_days", "failed_days"}
        kind = str(raw.get("kind"))
        if extra or kind not in KINDS or Path(name).name != name or name in {".", ".."}:
            raise ValueError(f"invalid store {name!r} in {path}")
        idle = float(cast(float, raw["idle_days"]))
        failed = float(cast(float, raw.get("failed_days", idle)))
        if idle <= 0 or failed <= 0:
            raise ValueError(f"retention for {name!r} must be positive")
        stores.append(Store(name, kind, idle, failed))
    limit, min_idle = float(data["max_total_gib"]), float(data["min_idle_hours"])
    if limit <= 0 or min_idle <= 0:
        raise ValueError("max_total_gib and min_idle_hours must be positive")
    root = Path(str(data["root"])).expanduser()
    return Config(root, limit, min_idle, tuple(data.get("protect", ())), tuple(stores))


def _directories(path: Path) -> Iterator[Path]:
    try:
        with os.scandir(path) as children:
            found = sorted(child.name for child in children if child.is_dir(follow_symlinks=False))
    except FileNotFoundError:
        return
    for name in found:
        yield path / name


def entries(root: Path, store: Store) -> Iterator[Entry]:
    for parent in _directories(root / store.name):
        if store.kind == "checkouts":
            yield Entry(store, parent)
            continue
        for path in _directories(parent):
            if path.name != PAIRED_OUTPUT:
                yield Entry(store, path)


class Usage:
    """Entries that running processes have open or name in their arguments."""

    def __init__(self, root: Path, *, refresh_seconds: float = 20) -> None:
        self.prefix: str = f"{root}{os.sep}"
        self.refresh_seconds: float = refresh_seconds
        self.loaded: float = 0.0
        self.opened: list[str] = []
        self.commands: str = ""

    def refresh(self) -> None:
        files = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "-u", str(os.getuid()), "-Fn"],
            capture_output=True, text=True, errors="replace", check=False,
        )
        processes = subprocess.run(
            ["/bin/ps", "axo", "command"],
            capture_output=True, text=True, errors="replace", check=False,
        )
        if not files.stdout or not processes.stdout:
            raise RuntimeError("could not inspect running processes")
        self.opened = [
            line[1:] for line in files.stdout.splitlines() if line.startswith(f"n{self.prefix}")
        ]
        self.commands = processes.stdout
        self.loaded = time.monotonic()

    def busy(self, path: Path) -> bool:
        if not self.loaded or time.monotonic() - self.loaded > self.refresh_seconds:
            self.refresh()
        text = str(path)
        # Commands may spell the root through the ~/.builds symlink.
        relative = text.removeprefix(self.prefix)
        return relative in self.commands or any(
            name == text or name.startswith(f"{text}{os.sep}") for name in self.opened
        )


def scan(path: Path, protect: tuple[str, ...] = ()) -> Scan:
    """Walk the whole tree: age, allocated size, Git repositories, protected names."""
    now = time.time() + 60
    result = Scan(newest=path.lstat().st_mtime)
    pending = [path]
    while pending:
        directory = pending.pop()
        names: set[str] = set()
        with os.scandir(directory) as children:
            for child in children:
                info = child.stat(follow_symlinks=False)
                names.add(child.name)
                if info.st_mtime <= now:  # unpacked archives can carry future dates
                    result.newest = max(result.newest, info.st_mtime)
                result.size += info.st_blocks * 512
                if any(fnmatch.fnmatch(child.name, pattern) for pattern in protect):
                    result.protected = child.name
                if child.name == ".git":
                    result.checkouts.append(directory)
                elif stat.S_ISDIR(info.st_mode):
                    pending.append(Path(child.path))
        if {"HEAD", "objects", "refs"} <= names:
            result.bare = True
    return result


def _git(directory: Path, *arguments: str) -> str:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment |= {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    command = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]
    result = subprocess.run(
        [*command, "-C", str(directory), *arguments],
        capture_output=True, text=True, errors="replace", timeout=300, env=environment, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip().splitlines()[-1][:160] if result.stderr else "git failed")
    return result.stdout


def _common_directory(checkout: Path) -> Path:
    output = _git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(output.strip()).resolve()


def unsaved_work(checkout: Path, root: Path) -> str:
    """Describe work that exists only in this checkout, or return an empty string."""
    try:
        top = Path(_git(checkout, "rev-parse", "--show-toplevel").strip())
        if top.resolve() != checkout.resolve():
            return "unreadable Git metadata"
        changes = _git(
            checkout, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"
        ).splitlines()
        if any(line[3:].strip('"/') not in OUTPUT_LINKS for line in changes):
            return "uncommitted changes"
        if _common_directory(checkout).is_relative_to(root):
            # The repository itself is stored here, so its commits need another home.
            if _git(checkout, "stash", "list").strip():
                return "stashed changes"
            remotes = _git(checkout, "remote").split()
            urls = [_git(checkout, "remote", "get-url", name).strip() for name in remotes]
            if any(f"{os.sep}{root.name}{os.sep}" in url or "/.builds/" in url for url in urls):
                return "remote is also under the build root"
            revisions = ("HEAD", "--branches", "--tags", "--not", "--remotes")
            if _git(checkout, "rev-list", "-n1", *revisions).strip():
                return "unpushed commits"
        elif not _git(checkout, "for-each-ref", "--contains", "HEAD", "--count=1").strip():
            return "commits outside every branch"
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        return f"unreadable Git metadata: {error}"
    return ""


def source_marker(path: Path) -> Path:
    return path.with_name(f"{path.name}.source")


def checkout_gone(path: Path) -> bool | None:
    """Whether the recorded checkout is gone; None when that cannot be established."""
    try:
        source = Path(source_marker(path).read_text(encoding="utf-8").strip())
    except (FileNotFoundError, UnicodeDecodeError):
        return None
    if not source.is_absolute():
        return None
    parts = source.parts
    if parts[1:2] == ("Volumes",) and len(parts) > 2 and not os.path.ismount(Path(*parts[:3])):
        return None
    return not os.path.lexists(source)


def _on_error(function: Callable[[str], object], target: str, error: BaseException) -> None:
    """Retry once after dropping modes and ACLs that test fixtures leave behind."""
    if not isinstance(error, PermissionError):
        raise error
    for path in (Path(target).parent, Path(target)):
        if path.is_dir() and not path.is_symlink():
            subprocess.run(["/bin/chmod", "-N", str(path)], capture_output=True, check=False)
            path.chmod(0o700)
    if function in (os.open, os.scandir, os.lstat) or function is os.rmdir:
        if Path(target).is_dir():
            shutil.rmtree(target)
            return
    function(target)


def delete(entry: Entry, found: Scan, root: Path) -> None:
    path = entry.path
    if path.is_symlink() or not path.resolve().is_relative_to(root) or path.parent == root:
        raise RuntimeError(f"refusing to delete outside a store: {path}")
    worktrees: list[tuple[Path, Path]] = []
    for checkout in found.checkouts:
        common = _common_directory(checkout)
        if not common.is_relative_to(root) and common.name == ".git":
            worktrees.append((common, checkout))
    shutil.rmtree(path, onexc=_on_error)
    if entry.store.kind == "checkouts":
        source_marker(path).unlink(missing_ok=True)
    for common, checkout in worktrees:
        # Drop only this registration. A plain prune would also forget unmounted worktrees.
        try:
            _git(common, "worktree", "remove", "--force", "--force", str(checkout))
        except RuntimeError:
            pass  # A submodule, or already unregistered.


class Collector:
    def __init__(self, config: Config, *, apply: bool, usage: Usage | None = None) -> None:
        self.config: Config = config
        self.root: Path = config.root.resolve(strict=True)
        self.apply: bool = apply
        self.usage: Usage = usage or Usage(self.root)
        self.now: float = time.time()

    def _delete(self, entry: Entry, found: Scan, reason: str) -> Outcome:
        if self.usage.busy(entry.path):
            return Outcome(entry, "keep", "in use", found)
        if self.apply:
            delete(entry, found, self.root)
        return Outcome(entry, "delete", reason, found)

    def evaluate(self, entry: Entry, *, retention: float | None = None) -> Outcome:
        limit = entry.retention if retention is None else retention
        found = Scan()
        try:
            if entry.store.kind == "checkouts" and retention is None:
                gone = checkout_gone(entry.path)
                if gone is not True:
                    reason = "checkout exists" if gone is False else "checkout unknown"
                    return Outcome(entry, "keep", reason, found)
            if entry.store.kind == "cargo" and not (entry.path / "CACHEDIR.TAG").is_file():
                return Outcome(entry, "keep", "not a Cargo directory", found)
            found = scan(entry.path, self.config.protect)
            if found.protected:
                return Outcome(entry, "keep", f"contains {found.protected}", found)
            if limit and self.now - found.newest < limit:
                return Outcome(entry, "keep", "recent", found)
            return self._remove_unless_unsaved(entry, found, "expired")
        except FileNotFoundError:
            return Outcome(entry, "keep", "changing", found)
        except (OSError, RuntimeError) as error:
            return Outcome(entry, "error", str(error), found)

    def _remove_unless_unsaved(self, entry: Entry, found: Scan, reason: str) -> Outcome:
        if found.bare:
            return Outcome(entry, "keep", "bare Git repository", found)
        for checkout in found.checkouts:
            problem = unsaved_work(checkout, self.root)
            if problem:
                return Outcome(entry, "keep", problem, found)
        return self._delete(entry, found, reason)

    def collect(self) -> list[Outcome]:
        self.usage.refresh()
        work = [entry for store in self.config.stores for entry in entries(self.root, store)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            outcomes = list(executor.map(self.evaluate, work))
        return self._enforce_limit(outcomes)

    def _enforce_limit(self, outcomes: list[Outcome]) -> list[Outcome]:
        # Count only what may be evicted. Protected work would otherwise hold the total
        # over the limit forever and cut every retention period to min_idle_hours.
        kept = [
            item for item in outcomes
            if item.reason == "recent" and item.entry.store.kind != "checkouts"
        ]
        total = sum(item.scan.size for item in kept)
        limit = self.config.max_total_gib * 2**30
        replaced: dict[Path, Outcome] = {}
        for item in sorted(kept, key=lambda candidate: candidate.scan.newest):
            if total <= limit:
                break
            if self.now - item.scan.newest < self.config.min_idle_hours * 3600:
                break
            # Re-check from scratch: the first pass may be many minutes old.
            outcome = self.evaluate(item.entry, retention=self.config.min_idle_hours * 3600)
            if outcome.action == "delete":
                outcome = Outcome(outcome.entry, "delete", "over the size limit", outcome.scan)
                total -= outcome.scan.size
            replaced[item.entry.path] = outcome
        return [replaced.get(item.entry.path, item) for item in outcomes]

    def clean_checkout(self, checkout: Path) -> list[Outcome]:
        """Remove finished output of one checkout now, regardless of its age."""
        self.usage.refresh()
        digests: set[str] = set()
        pending = [checkout.resolve()]
        while pending:
            directory = pending.pop()
            digests.add(hashlib.sha256(os.fsencode(directory)).hexdigest())
            if directory.is_dir():
                pending += [
                    child for child in _directories(directory)
                    if child.name not in {".git", "node_modules", ".build", "target"}
                ]
        short = {digest[:length] for digest in digests for length in (12, 16)}
        outcomes: list[Outcome] = []
        for store in self.config.stores:
            if store.kind != "runs":
                continue
            for entry in entries(self.root, store):
                match = PATH_HASH.search(entry.path.parent.name)
                if match and match.group(1) in short:
                    outcomes.append(self.evaluate(entry, retention=0))
        return outcomes


def report(outcomes: list[Outcome], *, apply: bool) -> str:
    verb = "deleted" if apply else "would delete"
    freed = sum(item.scan.size for item in outcomes if item.action == "delete")
    kept = sum(item.scan.size for item in outcomes if item.action != "delete")
    counts: Counter[tuple[str, str, str]] = Counter()
    sizes: Counter[tuple[str, str, str]] = Counter()
    for item in outcomes:
        group = (item.entry.store.name, item.action, item.reason.split(":")[0])
        counts[group] += 1
        sizes[group] += item.scan.size
    lines = [
        f"{verb} {sum(item.action == 'delete' for item in outcomes)} of {len(outcomes)} entries, "
        + f"{freed / 2**30:.1f} GiB; {kept / 2**30:.1f} GiB measured in kept entries"
    ]
    lines += [
        f"  {store}: {action} {count}, {sizes[store, action, why] / 2**30:.1f} GiB ({why})"
        for (store, action, why), count in sorted(counts.items())
    ]
    quiet = {"recent", "in use", "changing", "checkout exists"}
    attention = [item for item in outcomes if item.action != "delete" and item.reason not in quiet]
    if attention:
        lines.append("needs a look:")
        attention.sort(key=lambda item: item.scan.size, reverse=True)
        lines += [
            f"  {item.scan.size / 2**30:.1f} GiB {item.entry.path}: {item.reason}" for item in attention
        ]
    return "\n".join(lines) + "\n"


def _write_report(state: Path, content: str) -> None:
    descriptor, name = tempfile.mkstemp(prefix=".report.", dir=state)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.replace(name, state / "last-report.txt")


class Arguments(argparse.Namespace):
    apply: bool = False
    checkout: Path | None = None
    config: Path = CONFIG


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="builds-gc", description="Expire generated output under ~/.builds")
    parser.add_argument("--apply", action="store_true", help="delete; the default only previews")
    parser.add_argument("--checkout", type=Path, help="clean one checkout's Raven and Odin output now")
    parser.add_argument("--config", type=Path, default=CONFIG)
    options = parser.parse_args(arguments, namespace=Arguments())
    config = load_config(options.config)
    if not config.root.is_dir():
        print(f"{config.root} is unavailable (volume not mounted?); nothing to do")
        return 0
    state = STATE.expanduser()
    state.mkdir(parents=True, exist_ok=True)
    with (state / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another builds-gc is running", file=sys.stderr)
            return 75
        collector = Collector(config, apply=options.apply)
        checkout = options.checkout
        outcomes = collector.clean_checkout(checkout) if checkout else collector.collect()
        text = report(outcomes, apply=options.apply)
        if options.apply and not checkout:
            _write_report(state, time.strftime("%Y-%m-%d %H:%M:%S\n") + text)
    print(text, end="")
    return 1 if any(item.action == "error" for item in outcomes) else 0


if __name__ == "__main__":
    raise SystemExit(main())
