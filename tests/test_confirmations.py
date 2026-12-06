import unittest
from unittest.mock import patch

import wx

from accessible_ha.demo import DemoEntityController
from accessible_ha.gui.main_frame import MainFrame
from accessible_ha.models import Entity
from tests.test_main_frame import MemoryConfig
from tests.wx_test_app import get_wx_app


class ConfirmationRuleTests(unittest.TestCase):
    def test_which_actions_need_confirmation(self) -> None:
        lock = Entity("lock.door", "Door", "locked")
        self.assertTrue(lock.needs_confirmation("Unlock"))
        self.assertFalse(lock.needs_confirmation("Lock"))
        self.assertTrue(lock.needs_confirmation("Open latch"))
        garage = Entity("cover.garage", "Garage", "closed", attributes={"device_class": "garage"})
        self.assertTrue(garage.needs_confirmation("Open"))
        self.assertFalse(garage.needs_confirmation("Close"))
        blind = Entity("cover.blind", "Blind", "closed", attributes={"device_class": "blind"})
        self.assertFalse(blind.needs_confirmation("Open"))
        self.assertFalse(Entity("light.x", "X", "off").needs_confirmation("Turn on"))


class ConfirmationFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def _frame(self):
        frame = MainFrame(DemoEntityController(), MemoryConfig())
        self.addCleanup(lambda: (frame.Destroy(), wx.Yield()))
        return frame

    def test_declined_unlock_sends_nothing(self) -> None:
        frame = self._frame()
        lock = Entity("lock.door", "Door", "locked")
        with (
            patch.object(frame, "confirm_action", return_value=False) as confirm,
            patch.object(frame.controller, "perform_action") as perform,
        ):
            frame.execute_entity_action(lock, "Unlock")
        confirm.assert_called_once_with(lock, "Unlock")
        perform.assert_not_called()

    def test_accepted_unlock_is_performed_and_lock_is_not_asked(self) -> None:
        frame = self._frame()
        lock = Entity("lock.door", "Door", "locked")
        with (
            patch.object(frame, "confirm_action", return_value=True) as confirm,
            patch.object(frame.controller, "perform_action", return_value="done") as perform,
        ):
            frame.execute_entity_action(lock, "Unlock")
            frame.execute_entity_action(lock, "Lock")
        self.assertEqual(confirm.call_count, 1)
        self.assertEqual(perform.call_count, 2)


if __name__ == "__main__":
    unittest.main()
