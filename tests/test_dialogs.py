import unittest
from unittest.mock import patch

import wx

from accessible_ha.gui.dialogs import ConnectionDialog, SecondaryControlDialog, credential_store_label
from accessible_ha.models import Entity
from tests.wx_test_app import get_wx_app


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_connection_dialog_does_not_add_storage_or_http_checkbox(self) -> None:
        frame = wx.Frame(None)
        dialog = ConnectionDialog(frame)
        frame.Show()
        dialog.Show()
        self.assertFalse(hasattr(dialog, "remember_token"))
        self.assertFalse(hasattr(dialog, "allow_http"))
        dialog.address.SetFocus()
        dialog.address.Navigate(wx.NavigationKeyEvent.IsForward)
        wx.Yield()
        focus = wx.Window.FindFocus()
        if focus is None and wx.Platform == "__WXMAC__":
            self.assertTrue(dialog.token.AcceptsFocus())
        else:
            self.assertIs(focus, dialog.token)
        dialog.Destroy()
        frame.Destroy()

    def test_connection_dialog_can_open_with_saved_address(self) -> None:
        frame = wx.Frame(None)
        dialog = ConnectionDialog(frame, "https://ha.example")
        self.assertEqual(dialog.address.GetValue(), "https://ha.example")
        dialog.Destroy()
        frame.Destroy()

    def test_secondary_control_dialog_focuses_only_value_control(self) -> None:
        frame = wx.Frame(None)
        entity = Entity("light.desk", "Desk", "on", attributes={"brightness": 128})
        dialog = SecondaryControlDialog(frame, entity, entity.secondary_control())
        frame.Show()
        dialog.Show()
        wx.Yield()
        self.assertEqual(dialog.control.action, "Set brightness")
        focus = wx.Window.FindFocus()
        if focus is None and wx.Platform == "__WXMAC__":
            self.assertTrue(any(child.AcceptsFocus() for child in dialog.value_control.GetChildren()))
        else:
            self.assertIs(focus.GetParent(), dialog.value_control)
        dialog.Destroy()
        frame.Destroy()

    @patch("accessible_ha.gui.dialogs.platform.system", return_value="Windows")
    def test_windows_dialog_names_windows_credential_manager(self, _system) -> None:
        self.assertEqual(credential_store_label(), "Windows Credential Manager")

    @patch("accessible_ha.gui.dialogs.platform.system", return_value="Darwin")
    def test_macos_dialog_names_keychain(self, _system) -> None:
        self.assertEqual(credential_store_label(), "macOS Keychain")


if __name__ == "__main__":
    unittest.main()
