import unittest
from unittest.mock import Mock

from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.models import Entity


class ClimateActionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Mock()
        self.controller = LiveEntityController(self.client)
        self.entity = Entity(
            "climate.hall", "Hall", "heat_cool",
            attributes={"target_temp_low": 18, "target_temp_high": 22},
        )

    def test_low_and_high_send_both_ends_of_the_range(self) -> None:
        self.controller.perform_action(self.entity, "Set low temperature", 17.5)
        self.client.call_service.assert_called_with(
            "climate", "set_temperature", "climate.hall",
            {"target_temp_low": 17.5, "target_temp_high": 22.0},
        )
        self.controller.perform_action(self.entity, "Set high temperature", 24)
        self.client.call_service.assert_called_with(
            "climate", "set_temperature", "climate.hall",
            {"target_temp_low": 18.0, "target_temp_high": 24.0},
        )

    def test_inverted_range_is_rejected_before_sending(self) -> None:
        with self.assertRaises(ValueError):
            self.controller.perform_action(self.entity, "Set low temperature", 30)
        self.client.call_service.assert_not_called()

    def test_mode_preset_and_fan_use_their_services(self) -> None:
        for action, service, key in (
            ("Set HVAC mode", "set_hvac_mode", "hvac_mode"),
            ("Set preset", "set_preset_mode", "preset_mode"),
            ("Set fan mode", "set_fan_mode", "fan_mode"),
        ):
            self.controller.perform_action(self.entity, action, "x")
            self.client.call_service.assert_called_with("climate", service, "climate.hall", {key: "x"})

    def test_turn_off_uses_climate_service(self) -> None:
        self.controller.perform_action(self.entity, "Turn off")
        self.client.call_service.assert_called_with("climate", "turn_off", "climate.hall", None)


if __name__ == "__main__":
    unittest.main()
