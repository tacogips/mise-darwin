from __future__ import annotations

import os
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts.mise_darwin import builds_storage, command

MISE = shutil.which("mise")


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

    def test_odin_declaration(self) -> None:
        repo = Path(__file__).resolve().parents[1]
        profile = tomllib.loads((repo / "mise.macos-arm64.toml").read_text())
        source = repo / "dotfiles/.config/mise/conf.d/odin-build.toml"
        entry = profile["dotfiles"]["~/.config/mise/conf.d/odin-build.toml"]
        self.assertEqual(entry["mode"], "symlink")
        config = tomllib.loads(source.read_text())
        self.assertEqual(config["env"]["ODIN_BUILD_ROOT"],
                         "{{ env.ODIN_BUILD_ROOT | default(value=env.HOME ~ '/.builds/odin') }}")

    def test_odin_clean_home_activation(self) -> None:
        repo = Path(__file__).resolve().parents[1]
        source = repo / "dotfiles/.config/mise/conf.d/odin-build.toml"
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Clean Home"
        home.mkdir()
        xdg = home / "fixture config"
        conf = xdg / "mise/conf.d"
        conf.mkdir(parents=True)
        shutil.copyfile(source, conf / "odin-build.toml")
        scratch = [home / name for name in ("scratch dir", "scratch tmp", "scratch temp")]
        for path in scratch:
            path.mkdir()
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(xdg),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath,
               "TMPDIR": str(scratch[0]), "TMP": str(scratch[1]), "TEMP": str(scratch[2])}
        for override in (None, str(home / "custom root" / "odin")):
            if override is not None:
                env["ODIN_BUILD_ROOT"] = override
            result = command.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                  "-c", "import json,os; print(json.dumps([os.environ.get(k) for k in ('ODIN_BUILD_ROOT','TMPDIR','TMP','TEMP')]))"],
                                 capture=True, env=env)
            self.assertEqual(json.loads(result.stdout), [override or str(home / ".builds/odin"),
                                                         *(str(path) for path in scratch)])
            self.assertFalse(os.path.lexists(home / "builds"))
            self.assertFalse(os.path.lexists(home / ".builds"))

    def test_odin_activation_keeps_external_builds_link_untouched(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Linked Home"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        external = self.home.parent / "External SSD"
        external.mkdir()
        (home / ".builds").symlink_to(external, target_is_directory=True)
        source = Path(__file__).resolve().parents[1] / "dotfiles/.config/mise/conf.d/odin-build.toml"
        shutil.copyfile(source, conf / "odin-build.toml")
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath}
        result = subprocess.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                 "-c", "import os; print(os.environ['ODIN_BUILD_ROOT'])"],
                                env=env, capture_output=True, text=True, check=True)
        self.assertEqual(Path(result.stdout.strip()).resolve(), external / "odin")
        self.assertTrue((home / ".builds").is_symlink())
        self.assertEqual(list(external.iterdir()), [])
        self.assertFalse(os.path.lexists(home / "builds"))

    def test_odin_dropped_dot_changes_clean_home_activation(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        repo = Path(__file__).resolve().parents[1]
        source = (repo / "dotfiles/.config/mise/conf.d/odin-build.toml").read_text()
        home = self.home.parent / "Home With Spaces"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath}
        for text, expected in ((source, home / ".builds/odin"),
                               (source.replace("/.builds/", "/builds/"), home / "builds/odin")):
            (conf / "odin-build.toml").write_text(text)
            result = command.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                  "-c", "import os; print(os.environ['ODIN_BUILD_ROOT'])"],
                                 capture=True, env=env)
            self.assertEqual(result.stdout.strip(), str(expected))
        self.assertFalse(os.path.lexists(home / "builds"))
        self.assertFalse(os.path.lexists(home / ".builds"))

    def test_odin_invalid_template_fails_before_child_or_storage(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Template Failure Home"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        (conf / "odin-build.toml").write_text(
            '[env]\nODIN_BUILD_ROOT = "{{ missing_function() }}"\n', encoding="utf-8"
        )
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath}
        sentinel = home / "child executed"
        result = subprocess.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                 "-c", "from pathlib import Path; Path(__import__('sys').argv[1]).touch()",
                                 str(sentinel)], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing_function", result.stderr)
        self.assertFalse(sentinel.exists())
        self.assertFalse(os.path.lexists(home / "builds"))
        self.assertFalse(os.path.lexists(home / ".builds"))

    def test_odin_activation_preserves_existing_visible_builds(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Existing Home With Spaces"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        visible = home / "builds"
        visible.mkdir()
        marker = visible / "user data"
        marker.write_text("keep", encoding="utf-8")
        source = Path(__file__).resolve().parents[1] / "dotfiles/.config/mise/conf.d/odin-build.toml"
        shutil.copyfile(source, conf / "odin-build.toml")
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath}
        result = subprocess.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                 "-c", "import os; print(os.environ['ODIN_BUILD_ROOT'])"],
                                env=env, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), str(home / ".builds/odin"))
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
        self.assertEqual(list(visible.iterdir()), [marker])
        self.assertFalse(os.path.lexists(home / ".builds"))

    def test_odin_activation_preserves_dangling_visible_builds_link(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Home With Dangling Link"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        missing = home / "missing user storage"
        visible = home / "builds"
        visible.symlink_to(missing, target_is_directory=True)
        source = Path(__file__).resolve().parents[1] / "dotfiles/.config/mise/conf.d/odin-build.toml"
        shutil.copyfile(source, conf / "odin-build.toml")
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath}
        result = subprocess.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                 "-c", "import os; print(os.environ['ODIN_BUILD_ROOT'])"],
                                env=env, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), str(home / ".builds/odin"))
        self.assertTrue(visible.is_symlink())
        self.assertEqual(visible.readlink(), missing)
        self.assertFalse(missing.exists())
        self.assertFalse(os.path.lexists(home / ".builds"))

    def test_odin_activation_preserves_dangling_builds_link(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Disconnected Home"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        external = self.home.parent / "Missing External SSD"
        link = home / ".builds"
        link.symlink_to(external, target_is_directory=True)
        source = Path(__file__).resolve().parents[1] / "dotfiles/.config/mise/conf.d/odin-build.toml"
        shutil.copyfile(source, conf / "odin-build.toml")
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath}
        result = subprocess.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                 "-c", "import os; print(os.environ['ODIN_BUILD_ROOT'])"],
                                env=env, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), str(home / ".builds/odin"))
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.readlink(), external)
        self.assertFalse(external.exists())
        self.assertFalse(os.path.lexists(home / "builds"))

    def test_invalid_odin_configuration_fails_without_creating_builds(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Home With Spaces"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        (conf / "odin-build.toml").write_text("[env\ninvalid = true\n")
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath}
        sentinel = home / "child executed"
        result = subprocess.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                 "-c", "from pathlib import Path; Path(__import__('sys').argv[1]).touch()",
                                 str(sentinel)], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("TOML", result.stderr.upper())
        self.assertFalse(sentinel.exists())
        self.assertFalse(os.path.lexists(home / "builds"))
        self.assertFalse(os.path.lexists(home / ".builds"))

    def test_invalid_odin_configuration_preserves_existing_builds(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Broken Home With Spaces"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        visible = home / "builds"
        visible.mkdir()
        marker = visible / "user data"
        marker.write_text("keep", encoding="utf-8")
        (conf / "odin-build.toml").write_text("[env\ninvalid = true\n")
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath}
        result = subprocess.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                 "-c", "pass"], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("TOML", result.stderr.upper())
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
        self.assertEqual(list(visible.iterdir()), [marker])
        self.assertFalse(os.path.lexists(home / ".builds"))

    def test_odin_activation_propagates_child_failure_without_creating_builds(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Failure Home With Spaces"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        source = Path(__file__).resolve().parents[1] / "dotfiles/.config/mise/conf.d/odin-build.toml"
        shutil.copyfile(source, conf / "odin-build.toml")
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath}
        result = subprocess.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                 "-c", "import os,sys; print(os.environ['ODIN_BUILD_ROOT']); sys.exit(23)"],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertEqual(result.stdout.strip(), str(home / ".builds/odin"))
        self.assertFalse(os.path.lexists(home / "builds"))
        self.assertFalse(os.path.lexists(home / ".builds"))

    def test_odin_override_survives_child_failure_without_creating_storage(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        home = self.home.parent / "Override Failure Home"
        conf = home / "config/mise/conf.d"
        conf.mkdir(parents=True)
        source = Path(__file__).resolve().parents[1] / "dotfiles/.config/mise/conf.d/odin-build.toml"
        shutil.copyfile(source, conf / "odin-build.toml")
        override = home / "external storage" / "odin"
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "PATH": os.defpath, "ODIN_BUILD_ROOT": str(override)}
        result = subprocess.run([MISE, "-C", str(home), "exec", "--", sys.executable,
                                 "-c", "import os,sys; print(os.environ['ODIN_BUILD_ROOT']); sys.exit(23)"],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertEqual(result.stdout.strip(), str(override))
        self.assertFalse(override.exists())
        self.assertFalse(os.path.lexists(home / "builds"))
        self.assertFalse(os.path.lexists(home / ".builds"))

    def test_desktop_dotfile_previews_in_isolated_home(self) -> None:
        if MISE is None:
            self.skipTest("mise is unavailable")
        repo = Path(__file__).resolve().parents[1]
        home = self.home.parent / "Preview Home"
        checkout = home / "gits/tacogips/mise-darwin"
        checkout.mkdir(parents=True)
        for name in ("mise.toml", "mise.macos-arm64.toml", "mise.desktop.toml"):
            shutil.copyfile(repo / name, checkout / name)
        shutil.copytree(repo / "dotfiles", checkout / "dotfiles")
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
               "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data"),
               "MISE_OFFLINE": "1", "MISE_TRUSTED_CONFIG_PATHS": str(checkout),
               "PATH": os.defpath}
        base = [MISE, "-C", str(checkout), "-E", "macos-arm64", "-E", "desktop"]
        subprocess.run(base + ["config", "ls"], env=env, capture_output=True, text=True, check=True)
        for relative, expected in ((".config/raven/config.toml", 'desired: merge:storage'),
                                   (".config/mise/conf.d/odin-build.toml",
                                    "desired symlink: ~/.config/mise/conf.d/odin-build.toml -> ~/gits/tacogips/mise-darwin/dotfiles/.config/mise/conf.d/odin-build.toml")):
            target = home / relative
            result = subprocess.run(base + ["dot", "diff", str(target)], env=env,
                                    capture_output=True, text=True, check=True)
            self.assertIn(expected, result.stdout + result.stderr)
            if relative == ".config/raven/config.toml":
                self.assertIn('+build-dir = "~/.builds/raven/{workspace-name}-{workspace-path-hash}"',
                              result.stdout + result.stderr)
                self.assertIn('+home = "~/.builds/veil"', result.stdout + result.stderr)
            self.assertFalse(os.path.lexists(target))
        self.assertFalse(os.path.lexists(home / "builds"))
        self.assertFalse(os.path.lexists(home / ".builds"))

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
