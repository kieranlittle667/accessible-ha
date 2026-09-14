import unittest
from unittest.mock import Mock

import wx

from accessible_ha.gui.settings import (
    CustomHotkeyDialog,
    HOTKEY_DISABLED_LABEL,
    HotkeyValidationError,
    SettingsDialog,
    parse_global_hotkey,
)
from tests.wx_test_app import get_wx_app


class ViewSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_domain_visibility_uses_one_plain_list_and_toggle(self) -> None:
        frame = wx.Frame(None)
        dialog = SettingsDialog(frame, ["fan", "light"], {"fan"})
        self.assertEqual(dialog.domain_list.GetStrings(), ["Fans: hidden", "Lights: shown"])
        dialog.domain_list.SetSelection(0)
        dialog._toggle_selected(None)
        self.assertEqual(dialog.hidden_domains(), set())
        self.assertEqual(dialog.domain_list.GetString(0), "Fans: shown")
        dialog._toggle_selected(None)
        self.assertEqual(dialog.hidden_domains(), {"fan"})
        dialog.Destroy()
        frame.Destroy()

    def test_hotkey_text_is_normalized_and_parsed(self) -> None:
        normalized, binding = parse_global_hotkey("control + alt + h")
        self.assertEqual(normalized, "Ctrl+Alt+H")
        self.assertEqual(binding, (wx.MOD_CONTROL | wx.MOD_ALT, ord("H")))

    def test_unmodified_hotkey_is_rejected(self) -> None:
        with self.assertRaises(HotkeyValidationError):
            parse_global_hotkey("H")

    def test_dialog_returns_configured_global_hotkey(self) -> None:
        frame = wx.Frame(None)
        dialog = SettingsDialog(frame, ["fan"], set(), "Ctrl+Alt+H")
        self.assertEqual(dialog.hotkey(), "Ctrl+Alt+H")
        dialog.Destroy()
        frame.Destroy()

    def test_dialog_can_disable_global_hotkey_from_standard_list(self) -> None:
        frame = wx.Frame(None)
        dialog = SettingsDialog(frame, ["fan"], set(), "Ctrl+Alt+H")
        dialog.hotkey_list.SetSelection(dialog.hotkey_list.FindString(HOTKEY_DISABLED_LABEL))
        self.assertEqual(dialog.hotkey(), "")
        dialog.Destroy()
        frame.Destroy()

    def test_dialog_returns_automatic_update_frequency(self) -> None:
        frame = wx.Frame(None)
        dialog = SettingsDialog(frame, ["fan"], set(), update_frequency="Daily")
        self.assertEqual(dialog.update_frequency(), "Daily")
        dialog.update_frequency_choice.SetSelection(
            dialog.update_frequency_choice.FindString("Never")
        )
        self.assertEqual(dialog.update_frequency(), "Never")
        dialog.Destroy()
        frame.Destroy()

    def test_custom_hotkey_is_built_from_accessible_lists(self) -> None:
        frame = wx.Frame(None)
        dialog = CustomHotkeyDialog(frame, "Ctrl+Alt+H")
        self.assertEqual(
            dialog.modifier_list.GetStrings(),
            ["Ctrl: included", "Alt: included", "Shift: not included"],
        )
        dialog.modifier_list.SetSelection(2)
        dialog._toggle_modifier(None)
        dialog.key_list.SetSelection(dialog.key_list.FindString("K"))
        dialog._update_preview()
        self.assertEqual(dialog.hotkey(), "Ctrl+Alt+Shift+K")
        self.assertEqual(dialog.preview.GetValue(), "Ctrl+Alt+Shift+K")
        dialog.Destroy()
        frame.Destroy()

    def test_custom_hotkey_can_be_added_to_settings_selection(self) -> None:
        frame = wx.Frame(None)
        dialog = SettingsDialog(frame, ["fan"], set())
        dialog._select_hotkey("Alt+Shift+9")
        self.assertEqual(dialog.hotkey(), "Alt+Shift+9")
        dialog.Destroy()
        frame.Destroy()

    def test_enter_toggles_selected_entity_view(self) -> None:
        frame = wx.Frame(None)
        dialog = SettingsDialog(frame, ["fan"], set())
        event = Mock()
        event.GetKeyCode.return_value = wx.WXK_RETURN
        dialog._on_domain_key(event)
        self.assertEqual(dialog.hidden_domains(), {"fan"})
        dialog.Destroy()
        frame.Destroy()


if __name__ == "__main__":
    unittest.main()
