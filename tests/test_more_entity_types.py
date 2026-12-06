import unittest
from unittest.mock import Mock

import wx

from accessible_ha.gui.dialogs import SecondaryControlDialog
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.models import Entity
from tests.wx_test_app import get_wx_app


def _sent(entity: Entity, action: str, value=None):
    client = Mock()
    LiveEntityController(client).perform_action(entity, action, value)
    return client.call_service.call_args.args


class EntityTypeTests(unittest.TestCase):
    def test_vacuum_actions_follow_supported_features(self) -> None:
        vacuum = Entity("vacuum.rob", "Rob", "docked", attributes={
            "supported_features": 8192 | 4 | 16 | 512, "fan_speed": "quiet", "fan_speed_list": ["quiet", "max"],
        })
        actions = vacuum.available_actions()
        self.assertEqual(actions[:4], ["Start cleaning", "Pause cleaning", "Return to dock", "Locate"])
        self.assertIn("Set cleaning power", actions)
        self.assertEqual(_sent(vacuum, "Return to dock")[:3], ("vacuum", "return_to_base", "vacuum.rob"))
        self.assertEqual(_sent(vacuum, "Set cleaning power", "max")[3], {"fan_speed": "max"})

    def test_valve_and_position(self) -> None:
        valve = Entity("valve.water", "Water", "open", attributes={"supported_features": 1 | 2 | 4, "current_position": 40})
        self.assertEqual(valve.available_actions()[:3], ["Open valve", "Close valve", "Set valve position"])
        self.assertEqual(_sent(valve, "Close valve")[:2], ("valve", "close_valve"))
        self.assertEqual(_sent(valve, "Set valve position", 55.2)[3], {"position": 55})

    def test_humidifier_and_water_heater(self) -> None:
        humidifier = Entity("humidifier.bed", "Bed", "on", attributes={
            "humidity": 50, "min_humidity": 30, "max_humidity": 80, "available_modes": ["auto", "sleep"], "mode": "auto"})
        self.assertEqual(humidifier.available_actions()[:3], ["Turn off", "Set humidity", "Set humidifier mode"])
        self.assertEqual(_sent(humidifier, "Set humidity", 60)[:4], ("humidifier", "set_humidity", "humidifier.bed", {"humidity": 60}))
        heater = Entity("water_heater.tank", "Tank", "eco", attributes={"temperature": 50, "operation_list": ["eco", "off"], "operation_mode": "eco"})
        self.assertEqual(_sent(heater, "Set water temperature", 55)[:2], ("water_heater", "set_temperature"))
        self.assertEqual(_sent(heater, "Set operation mode", "off")[3], {"operation_mode": "off"})

    def test_alarm_without_code_arms_and_disarms_directly(self) -> None:
        panel = Entity("alarm_control_panel.house", "House", "disarmed", attributes={"supported_features": 1 | 2 | 4})
        self.assertEqual(panel.available_actions()[:3], ["Arm home", "Arm away", "Arm night"])
        self.assertEqual(_sent(panel, "Arm away")[:2], ("alarm_control_panel", "alarm_arm_away"))
        armed = Entity("alarm_control_panel.house", "House", "armed_home", attributes={"supported_features": 1})
        self.assertEqual(armed.available_actions()[0], "Disarm")

    def test_alarm_with_code_asks_for_it_and_sends_it(self) -> None:
        armed = Entity("alarm_control_panel.house", "House", "armed_away", attributes={"code_format": "number"})
        control = armed.control_for_action("Disarm")
        self.assertEqual(control.kind, "code")
        self.assertEqual(armed.primary_action(), "Disarm")
        self.assertEqual(_sent(armed, "Disarm", "1234")[:4],
                         ("alarm_control_panel", "alarm_disarm", "alarm_control_panel.house", {"code": "1234"}))

    def test_lock_open_latch_only_when_supported(self) -> None:
        lock = Entity("lock.door", "Door", "locked", attributes={"supported_features": 1})
        self.assertEqual(lock.available_actions()[:2], ["Unlock", "Open latch"])
        self.assertEqual(_sent(lock, "Open latch")[:2], ("lock", "open"))
        self.assertNotIn("Open latch", Entity("lock.door", "Door", "locked").available_actions())

    def test_text_entity_edits_text(self) -> None:
        text = Entity("input_text.note", "Note", "hello")
        self.assertEqual(text.primary_action(), "Set text")
        self.assertEqual(_sent(text, "Set text", "bye")[:4], ("input_text", "set_value", "input_text.note", {"value": "bye"}))

    def test_light_colour_temperature_effect_and_fan_extras(self) -> None:
        light = Entity("light.desk", "Desk", "on", attributes={
            "brightness": 100, "supported_color_modes": ["color_temp"], "min_color_temp_kelvin": 2000,
            "max_color_temp_kelvin": 6500, "color_temp_kelvin": 3000, "effect_list": ["none", "rainbow"], "effect": "none"})
        actions = light.available_actions()
        self.assertIn("Set colour temperature", actions)
        self.assertIn("Set effect", actions)
        self.assertEqual(_sent(light, "Set colour temperature", 4000)[3], {"color_temp_kelvin": 4000})
        fan = Entity("fan.bed", "Bed fan", "on", attributes={"supported_features": 2 | 8, "oscillating": False})
        self.assertIn("Start oscillating", fan.available_actions())
        self.assertEqual(_sent(fan, "Start oscillating")[3], {"oscillating": True})

    def test_lawn_mower(self) -> None:
        mower = Entity("lawn_mower.m", "Mower", "docked", attributes={"supported_features": 1 | 2 | 4})
        self.assertEqual(mower.available_actions()[:3], ["Start mowing", "Pause mowing", "Return to dock"])
        self.assertEqual(_sent(mower, "Return to dock")[:2], ("lawn_mower", "dock"))

    def test_siren_turns_on(self) -> None:
        self.assertEqual(Entity("siren.s", "Siren", "off").primary_action(), "Turn on")


class CodeDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_code_dialog_uses_a_masked_text_box(self) -> None:
        frame = wx.Frame(None)
        entity = Entity("alarm_control_panel.house", "House", "armed_home", attributes={"code_format": "number"})
        dialog = SecondaryControlDialog(frame, entity, entity.control_for_action("Disarm"))
        self.assertTrue(dialog.value_control.GetWindowStyle() & wx.TE_PASSWORD)
        dialog.value_control.SetValue("4321")
        self.assertEqual(dialog.selected_value(), "4321")
        dialog.Destroy()
        frame.Destroy()


if __name__ == "__main__":
    unittest.main()
