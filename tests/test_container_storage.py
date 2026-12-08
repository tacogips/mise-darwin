from __future__ import annotations

import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from scripts.mise_darwin.container_storage import location, setup


class ContainerStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name) / "home"
        self.home.mkdir()
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))

    def test_dry_run_leaves_new_home_untouched(self) -> None:
        self.assertTrue(setup(self.home, dry_run=True))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_links_new_stores_without_replacing_existing_data(self) -> None:
        docker = location(self.home)
        self.assertEqual(docker.source, self.home / ".config/colima")
        self.assertEqual(docker.destination, self.home / ".builds/containers/docker")
        self.assertTrue(setup(self.home))
        self.assertTrue(docker.linked())
        self.assertFalse((self.home / "Library/Application Support/com.apple.container").exists())
        (docker.source / "data").write_text("existing", encoding="utf-8")
        self.assertTrue(setup(self.home))
        self.assertEqual((docker.destination / "data").read_text(encoding="utf-8"), "existing")

    def test_preserves_both_existing_colima_stores(self) -> None:
        legacy = self.home / ".colima"
        xdg = self.home / ".config/colima"
        legacy.mkdir()
        xdg.mkdir(parents=True)
        docker = location(self.home)
        self.assertEqual(docker.source, legacy)
        self.assertFalse(setup(self.home))
        self.assertFalse(docker.destination.exists())
        self.assertTrue(legacy.is_dir())
        self.assertTrue(xdg.is_dir())

    def test_reuses_relocated_store_and_reports_disconnected_volume(self) -> None:
        docker = location(self.home)
        external = self.home.parent / "external"
        external.mkdir()
        docker.destination.parent.parent.mkdir()
        docker.destination.parent.symlink_to(external)
        self.assertTrue(setup(self.home))
        self.assertTrue((external / "docker").is_dir())
        external.rename(external.with_name("disconnected"))
        self.assertFalse(setup(self.home))
        self.assertTrue(docker.linked())
        self.assertFalse(external.exists())

    def test_preserves_unrelated_dangling_symlink(self) -> None:
        legacy = self.home / ".colima"
        unavailable = self.home / "unavailable"
        legacy.symlink_to(unavailable)
        self.assertFalse(setup(self.home))
        self.assertEqual(legacy.readlink(), unavailable)
        self.assertFalse((self.home / ".config/colima").exists())

    def test_recognizes_migrated_legacy_colima_with_another_xdg_store(self) -> None:
        legacy = self.home / ".colima"
        legacy.mkdir()
        (self.home / ".config/colima").mkdir(parents=True)
        docker = location(self.home)
        disk = legacy / "disk"
        disk.write_text("existing", encoding="utf-8")
        (legacy / "absolute-link").symlink_to(disk)
        docker.destination.parent.mkdir(parents=True)
        legacy.rename(docker.destination)
        legacy.symlink_to(docker.destination)
        self.assertTrue(setup(self.home, dry_run=True))
        self.assertEqual((legacy / "absolute-link").read_text(encoding="utf-8"), "existing")
