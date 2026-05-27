import unittest
from unittest.mock import Mock

import wx

from accessible_ha.gui.administration import LiveAdministrationDialog


class AdministrationGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = wx.App(False)

    def test_category_navigation_does_not_move_focus_to_items(self) -> None:
        parent = wx.Frame(None)
        controller = Mock()
        controller.items.return_value = []
        dialog = LiveAdministrationDialog(parent, controller, Mock())
        dialog.section.SetFocus()
        dialog.section.SetSelection(1)
        dialog.on_section_change(None)
        self.assertIs(wx.Window.FindFocus(), dialog.section)
        dialog.Destroy()
        parent.Destroy()

    def test_connected_categories_include_system_information_and_logs(self) -> None:
        parent = wx.Frame(None)
        controller = Mock()
        controller.items.return_value = []
        dialog = LiveAdministrationDialog(parent, controller, Mock())
        self.assertIn("System information", dialog.section.GetStrings())
        self.assertIn("Logs", dialog.section.GetStrings())
        dialog.Destroy()
        parent.Destroy()


if __name__ == "__main__":
    unittest.main()
