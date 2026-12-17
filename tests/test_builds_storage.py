from __future__ import annotations

import os
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts.mise_darwin import builds_storage


class BuildsStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(temporary) / "home"
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ, clear=True))
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))

    def test_cargo_and_raven_build_dirs_stay_under_hidden_builds(self) -> None:
        repo = Path(__file__).resolve().parents[1]
        profile = tomllib.loads((repo / "mise.macos-arm64.toml").read_text())
        # Cargo resolves relative paths from the parent of ~/.cargo.
        expected = {
            ".cargo/config.toml": ".builds/rust-targets/{workspace-path-hash}",
            ".config/raven/config.toml": "~/.builds/raven/{workspace-name}-{workspace-path-hash}",
        }
        for path, pattern in expected.items():
            with self.subTest(path=path):
                entry = profile["dotfiles"][f"~/{path}/storage"]
                self.assertIs(entry["merge"], True)
                config = tomllib.loads((repo / "dotfiles" / path).read_text())
                self.assertEqual(config["build"]["build-dir"], pattern)

    def test_preview_leaves_all_stores_unchanged(self) -> None:
        for name, (source, destination) in builds_storage.locations(self.home).items():
            source.mkdir(parents=True)
            self.assertTrue(builds_storage.setup(self.home, name, migrate=False, dry_run=False))
            self.assertFalse(source.is_symlink())
            self.assertFalse(destination.exists())

    def test_migration_preserves_original_paths_after_moving_builds(self) -> None:
        stores = builds_storage.locations(self.home)
        with patch.object(builds_storage, "_require_idle"):
            for name, (source, _) in stores.items():
                source.mkdir(parents=True)
                (source / "data").write_text(name, encoding="utf-8")
                self.assertTrue(builds_storage.setup(self.home, name, migrate=True, dry_run=False))

        builds = self.home / ".builds"
        relocated = self.home.parent / "relocated"
        builds.rename(relocated)
        builds.symlink_to(relocated)
        for name, (source, destination) in stores.items():
            self.assertEqual(source.readlink(), destination)
            self.assertEqual((source / "data").read_text(encoding="utf-8"), name)

    def test_active_store_and_custom_rustup_home_are_preserved(self) -> None:
        source, target = builds_storage.locations(self.home)["rustup"]
        source.mkdir(parents=True)
        with patch.object(builds_storage, "_require_idle", side_effect=RuntimeError("open")):
            self.assertFalse(builds_storage.setup(self.home, "rustup", migrate=True, dry_run=False))
        with patch.dict(os.environ, {"RUSTUP_HOME": str(self.home / "custom")}):
            self.assertFalse(builds_storage.setup(self.home, "rustup", migrate=True, dry_run=False))
        self.assertTrue(source.is_dir())
        self.assertFalse(target.exists())

    def test_spotlight_exclusion_marker_is_idempotent_and_handles_missing_target(self) -> None:
        self.assertFalse(builds_storage.ensure_spotlight_excluded(self.home))

        broken_link = self.home / ".builds"
        broken_link.symlink_to(self.home.parent / "unmounted")
        self.assertFalse(builds_storage.ensure_spotlight_excluded(self.home))

        target = self.home.parent / "external_builds"
        target.mkdir()
        broken_link.unlink()
        broken_link.symlink_to(target)

        self.assertTrue(builds_storage.ensure_spotlight_excluded(self.home))
        self.assertTrue((target / ".metadata_never_index").is_file())
        self.assertFalse(builds_storage.ensure_spotlight_excluded(self.home))
