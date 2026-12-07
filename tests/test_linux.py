import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from accessible_ha import linux
from accessible_ha.accessibility.speech import ScreenReaderOutput
from accessible_ha.gui.dialogs import credential_store_label
from accessible_ha.security.credential_store import CredentialStore, CredentialStoreUnavailable
from tests.test_speech import FakePrismBackend, FakePrismContext, FakePrismModule


class NoKeyringError(Exception):
    pass


class LinuxTests(unittest.TestCase):
    def test_settings_go_under_xdg_config_home(self) -> None:
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}):
            path = linux.config_file()
            self.assertEqual(path, Path(folder) / "accessible-ha" / "accessible-ha.conf")
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)

    def test_relative_xdg_config_home_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as home, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": "relative/path", "HOME": home, "USERPROFILE": home}
        ):
            self.assertEqual(linux.config_file(), Path(home) / ".config" / "accessible-ha" / "accessible-ha.conf")

    def test_packaged_app_gives_programs_it_starts_the_original_library_path(self) -> None:
        with patch.object(sys, "platform", "linux"), patch.object(sys, "frozen", True, create=True), \
                patch.dict(os.environ, {"LD_LIBRARY_PATH": "/bundle", "LD_LIBRARY_PATH_ORIG": "/usr/lib/x"}):
            linux.restore_library_path()
            self.assertEqual(os.environ["LD_LIBRARY_PATH"], "/usr/lib/x")
            self.assertNotIn("LD_LIBRARY_PATH_ORIG", os.environ)
        with patch.object(sys, "platform", "linux"), patch.object(sys, "frozen", True, create=True), \
                patch.dict(os.environ, {"LD_LIBRARY_PATH": "/bundle"}):
            os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
            linux.restore_library_path()
            self.assertNotIn("LD_LIBRARY_PATH", os.environ)

    def test_library_path_is_left_alone_when_running_from_source(self) -> None:
        with patch.object(sys, "platform", "linux"), patch.object(sys, "frozen", False, create=True), \
                patch.dict(os.environ, {"LD_LIBRARY_PATH": "/mine"}):
            linux.restore_library_path()
            self.assertEqual(os.environ["LD_LIBRARY_PATH"], "/mine")

    @patch("accessible_ha.accessibility.speech.platform.system", return_value="Linux")
    def test_linux_speaks_through_prism(self, _system) -> None:
        backend = FakePrismBackend()
        output = ScreenReaderOutput()
        output._prism = FakePrismModule(FakePrismContext(backend, has_voice_over=False))
        self.assertTrue(output.speak("Light on"))
        self.assertEqual(backend.spoken, [("Light on", True)])

    @patch("accessible_ha.gui.dialogs.platform.system", return_value="Linux")
    def test_linux_dialog_names_the_desktop_keyring(self, _system) -> None:
        self.assertIn("keyring", credential_store_label())

    @patch("accessible_ha.security.credential_store.platform.system", return_value="Linux")
    def test_missing_keyring_says_what_to_install(self, _system) -> None:
        store = CredentialStore()
        with patch.object(store, "_keyring") as keyring:
            keyring.return_value.get_password.side_effect = NoKeyringError("no backend")
            with self.assertRaises(CredentialStoreUnavailable) as caught:
                store._get_password("accessible-ha", "account")
        self.assertIn("GNOME Keyring or KWallet", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
