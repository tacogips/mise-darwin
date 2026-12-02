"""Exercise the Fish Kiro launcher with a controlled model catalog."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


FISH = shutil.which("fish")
ALIASES = Path(__file__).resolve().parents[1] / "dotfiles/.config/fish/conf.d/shared-aliases.fish"


@unittest.skipUnless(FISH and shutil.which("jq"), "requires Fish and jq")
class KiroFishTests(unittest.TestCase):
    def run_kr(
        self, models: list[dict[str, str]], catalog_status: int = 0,
    ) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as temporary:
            fake = Path(temporary) / "kiro-cli"
            fake.write_text("""#!/bin/sh
if [ "$2" = "--list-models" ]; then
    printf '%s\n' "$TEST_KIRO_CATALOG"
    exit "$TEST_KIRO_CATALOG_STATUS"
fi
printf '%s\n' "$@"
""")
            fake.chmod(0o755)
            env = dict(
                os.environ,
                PATH=os.pathsep.join((temporary, os.environ["PATH"])),
                TEST_KIRO_CATALOG=json.dumps({"models": models}, indent=2),
                TEST_KIRO_CATALOG_STATUS=str(catalog_status),
            )
            return subprocess.run(
                [str(FISH), "--no-config", "-c", 'source "$argv[1]"; kr "hello world"', str(ALIASES)],
                env=env, capture_output=True, text=True, timeout=10,
            )

    def test_uses_catalog_id_and_forwards_arguments(self) -> None:
        result = self.run_kr([
            {"model_id": "ergo-next", "model_name": "Amazon Ergo 2.0"},
            {"model_id": "catalog-model-id", "model_name": "Amazon Ergo"},
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            ["chat", "--trust-all-tools", "--model", "catalog-model-id", "hello world"],
        )

    def test_unavailable_or_ambiguous_model_does_not_launch_chat(self) -> None:
        for models, message in (
            ([], "does not list Amazon Ergo 1.0"),
            ([{"model_id": "ergo"}, {"model_id": "ergo-1-0"}], "Multiple Amazon Ergo 1.0 model IDs match: ergo, ergo-1-0"),
        ):
            with self.subTest(models=models):
                result = self.run_kr(models)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn(message, result.stderr)

    def test_failed_model_lookup_does_not_launch_chat(self) -> None:
        result = self.run_kr([{"model_id": "ergo"}], catalog_status=1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
