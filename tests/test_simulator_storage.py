from __future__ import annotations

import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts.mise_darwin import simulator_storage


class SimulatorStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(temporary) / "home"
        self.home.mkdir()
        self.source, self.destination = simulator_storage.locations(self.home)
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))

    def existing_device_set(self) -> None:
        self.source.mkdir(parents=True)
        (self.source / "device_set.plist").write_text("existing", encoding="utf-8")

    def test_new_setup_is_idempotent(self) -> None:
        self.assertTrue(simulator_storage.setup(self.home))
        self.assertTrue(simulator_storage.is_linked(self.source, self.destination))
        self.assertTrue(simulator_storage.setup(self.home))

    def test_dry_run_and_unconfirmed_setup_preserve_device_set(self) -> None:
        self.existing_device_set()
        self.assertFalse(simulator_storage.setup(self.home))
        self.assertTrue(simulator_storage.setup(self.home, migrate=True, dry_run=True))
        self.assertFalse(self.source.is_symlink())
        self.assertFalse(self.destination.parent.exists())

    def test_migration_preserves_existing_devices(self) -> None:
        self.existing_device_set()
        inode = self.source.stat().st_ino
        with patch.object(simulator_storage, "_require_idle") as idle:
            self.assertTrue(simulator_storage.setup(self.home, migrate=True))
            self.assertTrue(simulator_storage.setup(self.home, migrate=True))
        idle.assert_called_once()
        self.assertTrue(simulator_storage.is_linked(self.source, self.destination))
        self.assertEqual(self.destination.stat().st_ino, inode)
        self.assertEqual((self.source / "device_set.plist").read_text(encoding="utf-8"), "existing")

    def test_migration_refuses_existing_destination(self) -> None:
        self.existing_device_set()
        self.destination.mkdir(parents=True)
        self.assertFalse(simulator_storage.setup(self.home, migrate=True))
        self.assertTrue((self.source / "device_set.plist").is_file())
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_migration_keeps_data_when_link_creation_fails(self) -> None:
        self.existing_device_set()
        with (
            patch.object(simulator_storage, "_require_idle"),
            patch.object(simulator_storage, "_link", side_effect=PermissionError),
        ):
            self.assertFalse(simulator_storage.setup(self.home, migrate=True))
        self.assertTrue((self.source / "device_set.plist").is_file())
        self.assertFalse(self.destination.exists())

    def test_disconnected_build_volume_does_not_create_another_store(self) -> None:
        builds = self.home / ".builds"
        builds.symlink_to(self.home.parent / "disconnected")
        self.assertFalse(simulator_storage.setup(self.home))
        self.assertFalse(self.source.parent.exists())

    def test_link_follows_builds_to_its_new_location(self) -> None:
        self.assertTrue(simulator_storage.setup(self.home))
        builds = self.home / ".builds"
        volume = self.home.parent / "external"
        builds.rename(volume)
        builds.symlink_to(volume, target_is_directory=True)
        self.assertTrue(simulator_storage.is_linked(self.source, self.destination))
        self.assertEqual(self.source.resolve(), volume.resolve() / "ios-simulator/Devices")

    def test_migration_refuses_destination_in_the_source_tree(self) -> None:
        self.existing_device_set()
        (self.home / ".builds").symlink_to(self.source)
        self.assertFalse(simulator_storage.setup(self.home, migrate=True))
        self.assertFalse((self.source / "ios-simulator").exists())
