import unittest
from unittest.mock import patch

import wx

from accessible_ha.gui.main_frame import MainFrame
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.models import Entity
from tests.test_main_frame import DummyClient, MemoryConfig
from tests.wx_test_app import get_wx_app


class ConnectionLossTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def setUp(self) -> None:
        controller = LiveEntityController(DummyClient([Entity("light.a", "A", "on")]))
        controller.refresh()
        self.frame = MainFrame(controller, MemoryConfig())
        self.addCleanup(lambda: (self.frame.Destroy(), wx.Yield()))
        self.controller = controller

    def test_loss_is_announced_once_then_recovery_is_announced(self) -> None:
        with patch.object(self.frame, "announce_after_focus") as announce:
            for _ in range(3):
                self.frame._complete_auto_refresh(self.controller, "Could not connect.")
            self.assertEqual(announce.call_count, 1)
            self.assertIn("lost", announce.call_args.args[0])
            self.frame._complete_auto_refresh(self.controller, None)
            self.assertEqual(announce.call_args.args[0], "Connection to Home Assistant restored.")
            self.frame._complete_auto_refresh(self.controller, None)
            self.assertEqual(announce.call_count, 2)
            self.frame._complete_auto_refresh(self.controller, "Again.")
            self.assertEqual(announce.call_count, 3)

    def test_manual_refresh_failure_is_always_announced(self) -> None:
        with patch.object(self.frame, "announce_after_focus") as announce:
            self.frame._complete_auto_refresh(self.controller, "Nope.", "Logbook", True)
            self.frame._complete_auto_refresh(self.controller, "Nope.", "Logbook", True)
        self.assertEqual(announce.call_count, 2)


if __name__ == "__main__":
    unittest.main()
