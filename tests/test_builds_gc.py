from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import time
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts.mise_darwin import builds_gc
from scripts.mise_darwin.builds_gc import DAY, Collector, Config, Outcome, Store

REPO = Path(__file__).resolve().parents[1]
OLD = 10 * DAY


class IdleUsage(builds_gc.Usage):
    def refresh(self) -> None:
        self.loaded: float = time.monotonic()


def age(path: Path, seconds: float) -> None:
    moment = time.time() - seconds
    for directory, _, files in os.walk(path, topdown=False):
        for name in files:
            os.utime(Path(directory) / name, (moment, moment), follow_symlinks=False)
        os.utime(directory, (moment, moment))


class BuildsGcTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary: Path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root: Path = self.temporary / "builds"
        self.root.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
        }))

    def entry(self, relative: str, *, seconds: float = OLD) -> Path:
        path = self.root / relative
        path.mkdir(parents=True)
        (path / "output").write_text("x" * 5000)
        age(path, seconds)
        return path

    def collector(self, *, apply: bool = True, limit: float = 100) -> Collector:
        stores = (
            Store("raven", "runs", 1, 3), Store("rust-targets", "cargo", 7, 7),
            Store("swift", "checkouts", 2, 2),
        )
        config = Config(self.root, limit, 6, ("*.xcarchive",), stores)
        return Collector(config, apply=apply, usage=IdleUsage(self.root))

    def reasons(self, outcomes: list[Outcome]) -> dict[str, tuple[str, str]]:
        return {item.entry.path.name: (item.action, item.reason.split(":")[0]) for item in outcomes}

    def git(self, directory: Path, *arguments: str) -> None:
        _ = subprocess.run(["git", "-C", str(directory), *arguments], check=True, capture_output=True)

    def repository(self) -> Path:
        path = self.temporary / "source"
        path.mkdir()
        self.git(path, "init", "-q", "-b", "main")
        (path / "file").write_text("1")
        self.git(path, "add", ".")
        self.git(path, "commit", "-qm", "first")
        return path

    def test_retention_and_paired_output(self) -> None:
        old = self.entry("raven/app-0000000000000000/co.x")
        fresh = self.entry("raven/app-0000000000000000/co.y", seconds=0)
        failed = self.entry("raven/app-0000000000000000/run.0123456789abcdef", seconds=2 * DAY)
        paired = self.entry("raven/app-0000000000000000/_apalache-out")
        future = self.entry("raven/app-0000000000000000/future")
        os.utime(future / "output", (time.time() + OLD, time.time() + OLD))
        os.utime(future, (time.time() - OLD, time.time() - OLD))
        _ = self.collector(apply=False).collect()
        self.assertTrue(old.exists())
        _ = self.collector().collect()
        self.assertFalse(old.exists() or future.exists())
        self.assertTrue(fresh.exists() and failed.exists() and paired.exists())

    def test_deep_changes_and_running_processes_keep_an_entry(self) -> None:
        path = self.entry("raven/app/deep")
        (path / "a/b").mkdir(parents=True)
        (path / "a/b/new").write_text("x")
        os.utime(path, (0, 0))
        busy = self.entry("raven/app/busy")
        collector = self.collector()
        collector.usage.commands = "tool ~/.builds/raven/app/busy/output"
        found = self.reasons(collector.collect())
        self.assertEqual(found["deep"], ("keep", "recent"))
        self.assertEqual(found["busy"], ("keep", "in use"))
        self.assertTrue(busy.exists())

    def test_git_work_is_kept(self) -> None:
        source = self.repository()
        parent = self.root / "raven/app"
        parent.mkdir(parents=True)

        def clone(name: str) -> Path:
            (parent / name).mkdir()
            path = parent / name / "nested"
            self.git(source, "clone", "-q", str(source), str(path))
            return path

        def commit(path: Path) -> None:
            # Unique content, or identical commits would share one reachable hash.
            (path / "file").write_text(str(path))
            self.git(path, "commit", "-qam", "second")

        _ = clone("clean")
        (clone("linked") / ".raven").symlink_to("/elsewhere")
        (clone("modified") / "file").write_text("2")
        (clone("untracked") / "new").write_text("2")
        commit(clone("unpushed"))
        stashed = clone("stashed")
        (stashed / "file").write_text("2")
        self.git(stashed, "stash")
        self.git(clone("local"), "remote", "set-url", "origin", str(parent / "clean/nested"))
        self.git(source, "worktree", "add", "-q", "-b", "topic", str(parent / "branch/nested"))
        commit(parent / "branch/nested")
        self.git(source, "worktree", "add", "-q", "--detach", str(parent / "detached/nested"))
        commit(parent / "detached/nested")
        self.git(source, "clone", "-q", "--bare", str(source), str(parent / "bare/repo"))
        (parent / "broken/nested").mkdir(parents=True)
        (parent / "broken/nested/.git").write_text("gitdir: /missing\n")
        age(parent, OLD)

        found = self.reasons(self.collector().collect())
        expected = {
            "clean": ("delete", "expired"), "linked": ("delete", "expired"),
            "branch": ("delete", "expired"),
            "modified": ("keep", "uncommitted changes"), "untracked": ("keep", "uncommitted changes"),
            "unpushed": ("keep", "unpushed commits"), "stashed": ("keep", "stashed changes"),
            "local": ("keep", "remote is also under the build root"),
            "detached": ("keep", "commits outside every branch"),
            "bare": ("keep", "bare Git repository"), "broken": ("keep", "unreadable Git metadata"),
        }
        self.assertEqual(found, expected)
        for name, (action, _) in expected.items():
            self.assertEqual((parent / name).exists(), action == "keep", name)
        listed = subprocess.run(
            ["git", "-C", str(source), "worktree", "list"], capture_output=True, text=True, check=True
        ).stdout
        self.assertNotIn("branch/nested", listed)
        self.assertIn("detached/nested", listed)
        self.git(source, "rev-parse", "--verify", "topic")

    def test_checkout_output_needs_a_missing_source(self) -> None:
        present = self.temporary / "present"
        present.mkdir()
        sources = {
            "live": str(present), "gone": str(self.temporary / "gone"),
            "unmounted": "/Volumes/builds-gc-missing-volume/app", "archive": str(self.temporary / "gone"),
        }
        for name, source in sources.items():
            path = self.entry(f"swift/{name}")
            builds_gc.source_marker(path).write_text(source + "\n")
        _ = self.entry("swift/unmarked")
        (self.root / "swift/archive/App.xcarchive").mkdir()
        age(self.root / "swift/archive", OLD)
        found = self.reasons(self.collector().collect())
        self.assertEqual({name for name, (action, _) in found.items() if action == "delete"}, {"gone"})
        self.assertFalse((self.root / "swift/gone.source").exists())

    def test_cargo_directories_need_a_cache_tag(self) -> None:
        tagged = self.entry("rust-targets/ab/tagged")
        (tagged / "CACHEDIR.TAG").touch()
        age(tagged, OLD)
        plain = self.entry("rust-targets/ab/plain")
        _ = self.collector().collect()
        self.assertFalse(tagged.exists())
        self.assertTrue(plain.exists())

    def test_size_limit_evicts_oldest_first_but_not_active_entries(self) -> None:
        oldest = self.entry("raven/app/oldest", seconds=20 * 3600)
        newer = self.entry("raven/app/newer", seconds=10 * 3600)
        active = self.entry("raven/app/active", seconds=3600)
        size = builds_gc.scan(newer).size
        _ = self.collector(limit=2 * size / 2**30).collect()
        self.assertFalse(oldest.exists())
        self.assertTrue(newer.exists() and active.exists())
        _ = self.collector(limit=1 / 2**30).collect()
        self.assertFalse(newer.exists())
        self.assertTrue(active.exists())

    def test_protected_entries_do_not_count_toward_the_limit(self) -> None:
        protected = self.entry("raven/app/protected")
        (protected / ".git").write_text("gitdir: /missing\n")
        (protected / "large").write_bytes(b"x" * 500_000)
        age(protected, OLD)
        recent = self.entry("raven/app/recent", seconds=10 * 3600)
        limit = 2 * builds_gc.scan(recent).size / 2**30
        _ = self.collector(limit=limit).collect()
        self.assertTrue(protected.exists() and recent.exists())

    def test_restricted_directories_and_fifos_are_removed(self) -> None:
        path = self.entry("raven/app/restricted", seconds=0)
        (path / "locked").mkdir()
        (path / "locked/file").write_text("x")
        os.mkfifo(path / "pipe")
        age(path, OLD)
        (path / "locked").chmod(0o500)
        os.utime(path, (time.time() - OLD, time.time() - OLD))
        found = self.reasons(self.collector().collect())
        self.assertEqual(found["restricted"][0], "delete")
        self.assertFalse(path.exists())

    def test_clean_checkout_only_touches_its_own_output(self) -> None:
        checkout = self.temporary / "project"
        (checkout / "package").mkdir(parents=True)

        def digest(path: Path, length: int) -> str:
            return hashlib.sha256(os.fsencode(path.resolve())).hexdigest()[:length]

        own = self.entry(f"raven/project-{digest(checkout, 16)}/run", seconds=0)
        package = self.entry(f"raven/package-{digest(checkout / 'package', 12)}/run", seconds=0)
        other = self.entry("raven/project-0123456789abcdef/run", seconds=0)
        _ = self.collector().clean_checkout(checkout)
        self.assertFalse(own.exists() or package.exists())
        self.assertTrue(other.exists() and own.parent.exists())

    def test_main_reports_unmounted_root_and_held_lock(self) -> None:
        config = self.temporary / "config.toml"
        config.write_text(
            f'root = "{self.temporary / "missing"}"\nmax_total_gib = 1\nmin_idle_hours = 1\n[stores]\n'
        )
        with patch.object(builds_gc, "STATE", self.temporary / "state"), redirect_stdout(StringIO()) as out, \
                redirect_stderr(StringIO()):
            self.assertEqual(builds_gc.main(["--config", str(config)]), 0)
            self.assertIn("unavailable", out.getvalue())
            self.assertFalse((self.temporary / "missing").exists())
            config.write_text(config.read_text().replace("missing", "builds"))
            with patch.object(builds_gc.fcntl, "flock", side_effect=BlockingIOError):
                self.assertEqual(builds_gc.main(["--config", str(config)]), 75)

    def test_managed_declarations(self) -> None:
        config = builds_gc.load_config(REPO / "dotfiles/.config/builds-gc/config.toml")
        self.assertEqual({store.name for store in config.stores},
                         {"raven", "odin", "rust-targets", "cargo-target", "swift"})
        dotfiles = tomllib.loads((REPO / "mise.macos-arm64.toml").read_text())["dotfiles"]
        self.assertEqual(dotfiles["~/.config/builds-gc/config.toml"], {"mode": "symlink"})
        source = REPO / dotfiles["~/.local/bin/builds-gc"]["source"]
        self.assertTrue(os.access(source, os.X_OK))
        desktop = tomllib.loads((REPO / "mise.desktop.toml").read_text())
        agent = desktop["bootstrap"]["macos"]["launchd"]["agents"]["builds-gc"]
        self.assertIn("builds:gc", agent["args"])
        # launchd starts in / without a shell, so the profile must be explicit.
        self.assertEqual(agent["args"][:4], ["-E", "macos-arm64", "-E", "desktop"])
        self.assertEqual(agent["working_directory"], "{{ config_root }}")
        self.assertIn("builds:gc", desktop["tasks"])


if __name__ == "__main__":
    _ = unittest.main()
