from __future__ import annotations

import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, call, patch

from scripts.mise_darwin import tailscale


class TailscaleTests(unittest.TestCase):
    def test_retires_only_the_managed_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            launcher = home / ".local/bin/tailscale"
            launcher.parent.mkdir(parents=True)
            backup = launcher.with_name("tailscale.mise-darwin-backup")

            launcher.write_bytes(b"unrelated binary\xff")
            tailscale.retire_launcher(home, dry_run=False)
            self.assertEqual(launcher.read_bytes(), b"unrelated binary\xff")
            self.assertFalse(backup.exists())

            content = f"#!/path/to/python\n{tailscale.CLI_MARKER}\n"
            launcher.write_text(content)
            with redirect_stdout(StringIO()):
                tailscale.retire_launcher(home, dry_run=True)
                self.assertTrue(launcher.is_file())
                self.assertFalse(backup.exists())
                tailscale.retire_launcher(home, dry_run=False)
                tailscale.retire_launcher(home, dry_run=False)
            self.assertFalse(launcher.exists())
            self.assertEqual(backup.read_text(), content)

            launcher.symlink_to(backup)
            tailscale.retire_launcher(home, dry_run=False)
            self.assertTrue(launcher.is_symlink())

    @patch("scripts.mise_darwin.tailscale.retire_launcher")
    @patch("scripts.mise_darwin.tailscale._conflict", return_value="remove the GUI app")
    @patch("scripts.mise_darwin.tailscale.run")
    def test_existing_gui_defers_service_changes(
        self, run: MagicMock, conflict: MagicMock, retire: MagicMock,
    ) -> None:
        with redirect_stdout(StringIO()) as output:
            tailscale.apply()
        self.assertIn("setup deferred", output.getvalue())
        conflict.assert_called_once()
        retire.assert_not_called()
        run.assert_not_called()

    @patch("scripts.mise_darwin.tailscale.Path.is_file", return_value=True)
    @patch("scripts.mise_darwin.tailscale.retire_launcher")
    @patch("scripts.mise_darwin.tailscale._conflict", return_value=None)
    @patch("scripts.mise_darwin.tailscale._loaded", return_value=False)
    @patch("scripts.mise_darwin.tailscale.run")
    def test_new_service_leaves_interactive_sign_in_to_user(
        self, run: MagicMock, loaded: MagicMock, conflict: MagicMock,
        retire: MagicMock, installed: MagicMock,
    ) -> None:
        run.side_effect = [
            subprocess.CompletedProcess([], 0),
            subprocess.CompletedProcess([], 0, '{"BackendState":"NeedsLogin"}'),
        ]
        with redirect_stdout(StringIO()) as output:
            tailscale.apply()
        self.assertIn(tailscale.LOGIN_COMMAND, output.getvalue())
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            run.call_args_list[0].args[0],
            ("sudo", tailscale.BREW, "services", "start", "tailscale", "--sudo-service-user=root"),
        )

    @patch("scripts.mise_darwin.tailscale.Path.is_file", return_value=True)
    @patch("scripts.mise_darwin.tailscale.retire_launcher")
    @patch("scripts.mise_darwin.tailscale._conflict", return_value=None)
    @patch("scripts.mise_darwin.tailscale._loaded", return_value=True)
    @patch("scripts.mise_darwin.tailscale.run")
    def test_existing_service_enables_ssh_only_when_disabled(
        self, run: MagicMock, loaded: MagicMock, conflict: MagicMock,
        retire: MagicMock, installed: MagicMock,
    ) -> None:
        status = subprocess.CompletedProcess([], 0, '{"BackendState":"Running"}')
        run.side_effect = [
            status,
            subprocess.CompletedProcess([], 0, '{"RunSSH":false}'),
            subprocess.CompletedProcess([], 0),
            status,
            subprocess.CompletedProcess([], 0, '{"RunSSH":true}'),
        ]
        tailscale.apply()
        tailscale.apply()
        check_status = call([tailscale.CLI, "status", "--json", "--peers=false"],
                            capture=True, check=False)
        check_prefs = call([tailscale.CLI, "debug", "prefs"], capture=True, check=False)
        self.assertEqual(run.call_args_list, [
            check_status, check_prefs, call(["sudo", tailscale.CLI, "set", "--ssh"]),
            check_status, check_prefs,
        ])
