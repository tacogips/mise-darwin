"""Run the explicit, offline build storage integration check."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SOURCES = Path(__file__).resolve().parents[1] / "dotfiles/.config"
TEMP_KEYS = ("TMPDIR", "TMP", "TEMP")
ENV_PROBE = """
import json, os
print(json.dumps([os.environ.get(key) for key in ('ODIN_BUILD_ROOT', 'TMPDIR', 'TMP', 'TEMP')]))
"""
COMPILER = """#!/usr/bin/env fixture-python
import json
import os
from pathlib import Path
import sys

expected_root, expected_argv, journal, status = json.loads(os.environ["FIXTURE_COMPILER"])
if os.environ["ODIN_BUILD_ROOT"] != expected_root or sys.argv[1:] != expected_argv:
    sys.exit("Unexpected compiler root or argv: " + repr(sys.argv[1:]))
output = Path(sys.argv[3].removeprefix("-out:"))
scratch = Path(os.environ["TMPDIR"])
if (scratch.parent != output.parent or not scratch.name.startswith("run-")
        or not scratch.is_dir() or scratch.is_symlink()
        or any(Path(os.environ[key]) != scratch for key in ("TMP", "TEMP"))):
    sys.exit("Unexpected compiler scratch directory: " + str(scratch))
(scratch / "scratch marker").write_text("temporary", encoding="utf-8")
with Path(journal).open("x", encoding="utf-8") as stream:
    json.dump(str(scratch), stream)
if status == 0:
    output.write_text("fixture output", encoding="utf-8")
sys.exit(status)
"""


class ConsumerChecks(unittest.TestCase):
    def __init__(self, method: str, mise: str, raven: Path, odin: Path) -> None:
        super().__init__(method)
        self.mise = mise
        self.raven = raven
        self.odin = odin

    def setUp(self) -> None:
        self.fixture = Path(self.enterContext(
            tempfile.TemporaryDirectory(prefix="Build Consumer ")
        )).resolve()
        self.home = self.fixture / "Clean Home"
        self.home.mkdir()
        self.project = self.fixture / "Project One"
        self.project.mkdir()
        self.alias = self.fixture / "Project Alias"
        self.alias.symlink_to(self.project, target_is_directory=True)
        self.bin = self.fixture / "Fixture Bin"
        self.bin.mkdir()
        (self.bin / "fixture-python").symlink_to(sys.executable)
        compiler = self.bin / "odin"
        compiler.write_text(COMPILER, encoding="utf-8")
        compiler.chmod(0o700)
        self.config = self.home / "config"
        self.raven_config = self.config / "raven/config.toml"
        self.odin_config = self.config / "mise/conf.d/odin-build.toml"
        for config in (self.raven_config, self.odin_config):
            config.parent.mkdir(parents=True)
            shutil.copyfile(SOURCES / config.relative_to(self.config), config)
        self.env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_CACHE_HOME": str(self.home / "cache"),
            "XDG_DATA_HOME": str(self.home / "data"),
            "XDG_STATE_HOME": str(self.home / "state"),
            "MISE_OFFLINE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PATH": str(self.bin) + os.pathsep + os.defpath,
        }
        for key in TEMP_KEYS:
            scratch = self.fixture / f"Parent {key}"
            scratch.mkdir()
            self.env[key] = str(scratch)

    def invoke(self, argv: list[str], status: int = 0) -> str:
        self.assertFalse(os.path.lexists(self.home / "builds"))
        result = subprocess.run(
            argv, cwd=self.fixture, env=self.env, text=True, capture_output=True, timeout=60,
        )
        self.assertFalse(os.path.lexists(self.home / "builds"), f"{argv} created HOME/builds")
        self.assertEqual(result.returncode, status, f"{argv}\n{result.stdout}{result.stderr}")
        return result.stdout.strip()

    def raven_cli(self, *flags: str) -> str:
        return self.invoke([
            sys.executable, "-B", str(self.raven), "--project", str(self.alias), *flags,
        ])

    def mise_exec(self, *args: str, status: int = 0) -> str:
        return self.invoke([self.mise, "exec", "--", sys.executable, "-B", *args], status)

    def check_activation(self, root: Path) -> None:
        observed = json.loads(self.mise_exec("-c", ENV_PROBE))
        self.assertEqual(observed, [str(root), *(self.env[key] for key in TEMP_KEYS)])

    def check_consumers(self, raven_root: Path, odin_root: Path) -> None:
        configs = self.invoke([self.mise, "config", "ls"])
        self.assertIn(str(self.odin_config.relative_to(self.home)), configs)
        digest = hashlib.sha256(os.fsencode(self.project)).hexdigest()
        raven_target = raven_root.resolve() / f"Project-One-{digest[:16]}"
        odin_target = odin_root.resolve() / f"Project One-{digest[:12]}"
        local = self.project / ".raven"
        self.assertEqual(self.raven_cli("--print-path"), str(raven_target))
        self.assertEqual(self.raven_cli("--print-home"), str(raven_target))
        self.check_activation(odin_root)
        for path in (raven_root, odin_root, local, self.project / "_apalache-out"):
            self.assertFalse(os.path.lexists(path), f"Lookup created {path}")

        for _ in range(2):
            self.raven_cli()
            for link, target in ((local, raven_target),
                                 (self.project / "_apalache-out", raven_target / "_apalache-out")):
                self.assertTrue(link.is_symlink())
                self.assertEqual(link.readlink(), target)
                self.assertTrue(target.is_dir())
            self.assertEqual(self.raven_cli("--print-home"), str(raven_target))

        output = odin_target / "Project One"
        flags = ["-define:LABEL=two words"]
        expected_argv = ["build", str(self.project), f"-out:{output}", *flags]
        scratch_paths: set[Path] = set()
        for status in (23, 0):
            journal = self.fixture / f"Compiler {status}.json"
            self.env["FIXTURE_COMPILER"] = json.dumps([
                str(odin_root), expected_argv, str(journal), status,
            ])
            self.mise_exec(str(self.odin), "build", str(self.alias), *flags, status=status)
            scratch = Path(json.loads(journal.read_text(encoding="utf-8")))
            self.assertNotIn(scratch, scratch_paths)
            scratch_paths.add(scratch)
            self.assertFalse(os.path.lexists(scratch))
            self.assertEqual(list(odin_target.iterdir()), [output] if status == 0 else [])
            if status == 0:
                self.assertEqual(output.read_text(encoding="utf-8"), "fixture output")
            self.check_activation(odin_root)
            for key in TEMP_KEYS:
                self.assertEqual(list(Path(self.env[key]).iterdir()), [])

    def test_default(self) -> None:
        self.check_consumers(self.home / ".builds/raven", self.home / ".builds/odin")

    def test_spaced_overrides(self) -> None:
        raven = self.fixture / "Custom Raven"
        odin = self.fixture / "Custom Odin"
        self.env.update(RAVEN_BUILD_ROOT=str(raven), ODIN_BUILD_ROOT=str(odin))
        self.check_consumers(raven, odin)
        self.assertFalse(os.path.lexists(self.home / ".builds"))

    def test_external_link(self) -> None:
        volume = self.fixture / "External SSD/builds"
        volume.mkdir(parents=True)
        link = self.home / ".builds"
        link.symlink_to(volume, target_is_directory=True)
        self.check_consumers(link / "raven", link / "odin")
        self.assertEqual(link.readlink(), volume)

    def test_raven_keeps_existing_local_output(self) -> None:
        local = self.project / ".raven"
        local.mkdir()
        marker = local / "Existing Output"
        marker.write_text("keep", encoding="utf-8")
        self.raven_cli()
        self.assertFalse(local.is_symlink())
        self.assertEqual(self.raven_cli("--print-home"), str(local))
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
        self.assertFalse(os.path.lexists(self.home / ".builds"))

    def test_dropped_dot_controls(self) -> None:
        raven_baseline = Path(self.raven_cli("--print-path"))
        self.assertEqual(raven_baseline.parent, self.home / ".builds/raven")
        self.check_activation(self.home / ".builds/odin")

        raven_source = self.raven_config.read_text(encoding="utf-8")
        self.raven_config.write_text(raven_source.replace("/.builds/", "/builds/"), encoding="utf-8")
        self.assertEqual(Path(self.raven_cli("--print-path")).parent, self.home / "builds/raven")
        self.raven_config.write_text(raven_source, encoding="utf-8")
        self.assertEqual(self.raven_cli("--print-path"), str(raven_baseline))

        odin_source = self.odin_config.read_text(encoding="utf-8")
        self.odin_config.write_text(odin_source.replace("/.builds/", "/builds/"), encoding="utf-8")
        self.check_activation(self.home / "builds/odin")
        self.odin_config.write_text(odin_source, encoding="utf-8")
        self.check_activation(self.home / ".builds/odin")
        for path in (self.home / ".builds", self.project / ".raven", self.project / "_apalache-out"):
            self.assertFalse(os.path.lexists(path))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raven_checkout", type=Path)
    parser.add_argument("ign_template_checkout", type=Path)
    args = parser.parse_args()
    raven = args.raven_checkout.resolve() / "cli/build_paths.py"
    odin = args.ign_template_checkout.resolve() / "odin-v1/scripts/odin-build.py"
    for source in (raven, odin, odin.with_name("odin_paths.py")):
        if not source.is_file() or not os.access(source, os.R_OK):
            parser.error(f"required consumer file is missing or unreadable: {source}")
    mise = shutil.which("mise")
    if mise is None:
        parser.error("mise must be installed")
    names = unittest.defaultTestLoader.getTestCaseNames(ConsumerChecks)
    if not names:
        parser.error("no integration cases discovered")
    suite = unittest.TestSuite(ConsumerChecks(name, mise, raven, odin) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.testsRun != len(names) or result.skipped:
        print("All integration cases must run without skips.", file=sys.stderr)
        return 1
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
