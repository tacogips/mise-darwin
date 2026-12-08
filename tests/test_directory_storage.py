from __future__ import annotations

import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts.mise_darwin import directory_storage


class DirectoryStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(temporary) / "home"
        self.home.mkdir()
        self.source = self.home / "Library/Tool/data"
        self.destination = self.home / ".builds/tool/data"
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))

    def setup_storage(self, *, migrate: bool = False, dry_run: bool = False) -> bool:
        return directory_storage.setup_directory(
            self.home, self.source, self.destination,
            label="test store", require_idle=self.require_idle,
            migrate=migrate, dry_run=dry_run,
        )

    def require_idle(self) -> None:
        pass

    def existing_store(self) -> None:
        self.source.mkdir(parents=True)
        (self.source / "state.json").write_text("existing", encoding="utf-8")

    def test_new_setup_is_idempotent(self) -> None:
        self.assertTrue(self.setup_storage())
        self.assertTrue(directory_storage.is_linked(self.source, self.destination))
        self.assertTrue(self.setup_storage())

    def test_dry_run_and_unconfirmed_setup_preserve_store(self) -> None:
        self.existing_store()
        self.assertFalse(self.setup_storage())
        self.assertTrue(self.setup_storage(migrate=True, dry_run=True))
        self.assertFalse(self.source.is_symlink())
        self.assertFalse(self.destination.parent.exists())

    def test_migration_preserves_existing_data(self) -> None:
        self.existing_store()
        inode = self.source.stat().st_ino
        with patch.object(self, "require_idle") as idle:
            self.assertTrue(self.setup_storage(migrate=True))
            self.assertTrue(self.setup_storage(migrate=True))
        idle.assert_called_once()
        self.assertTrue(directory_storage.is_linked(self.source, self.destination))
        self.assertEqual(self.destination.stat().st_ino, inode)
        self.assertEqual((self.source / "state.json").read_text(encoding="utf-8"), "existing")

    def test_migration_refuses_existing_destination(self) -> None:
        self.existing_store()
        self.destination.mkdir(parents=True)
        self.assertFalse(self.setup_storage(migrate=True))
        self.assertTrue((self.source / "state.json").is_file())
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_migration_keeps_data_when_link_creation_fails(self) -> None:
        self.existing_store()
        with (
            patch.object(self, "require_idle"),
            patch.object(directory_storage, "_link", side_effect=PermissionError),
        ):
            self.assertFalse(self.setup_storage(migrate=True))
        self.assertTrue((self.source / "state.json").is_file())
        self.assertFalse(self.destination.exists())

    def test_disconnected_build_volume_does_not_create_another_store(self) -> None:
        builds = self.home / ".builds"
        builds.symlink_to(self.home.parent / "disconnected")
        self.assertFalse(self.setup_storage())
        self.assertFalse(self.source.parent.exists())

    def test_link_follows_builds_to_its_new_location(self) -> None:
        self.assertTrue(self.setup_storage())
        builds = self.home / ".builds"
        volume = self.home.parent / "external"
        builds.rename(volume)
        builds.symlink_to(volume, target_is_directory=True)
        self.assertTrue(directory_storage.is_linked(self.source, self.destination))
        self.assertEqual(self.source.resolve(), volume.resolve() / "tool/data")

    def test_migration_refuses_destination_in_the_source_tree(self) -> None:
        self.existing_store()
        (self.home / ".builds").symlink_to(self.source)
        self.assertFalse(self.setup_storage(migrate=True))
        self.assertFalse((self.source / "tool").exists())
