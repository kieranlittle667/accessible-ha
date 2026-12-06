import unittest

from accessible_ha.models import Entity


class StateWordingTests(unittest.TestCase):
    def test_binary_sensor_uses_device_class_words(self) -> None:
        cases = (
            ("door", "on", "open"), ("door", "off", "closed"), ("motion", "on", "motion detected"),
            ("motion", "off", "clear"), ("moisture", "on", "wet"), ("battery", "on", "low"),
            ("problem", "off", "OK"), ("smoke", "on", "smoke detected"),
        )
        for device_class, state, spoken in cases:
            with self.subTest(device_class=device_class, state=state):
                entity = Entity("binary_sensor.x", "X", state, attributes={"device_class": device_class})
                self.assertEqual(entity.state_summary(), spoken)

    def test_binary_sensor_without_class_or_with_unknown_state_is_unchanged(self) -> None:
        self.assertEqual(Entity("binary_sensor.x", "X", "on").state_summary(), "on")
        self.assertEqual(Entity("binary_sensor.x", "X", "unavailable", attributes={"device_class": "door"}).state_summary(), "unavailable")
        self.assertEqual(Entity("binary_sensor.x", "X", "on", attributes={"device_class": "new_thing"}).state_summary(), "on")

    def test_weather_conditions_are_spoken_as_words(self) -> None:
        for condition, spoken in (("partlycloudy", "partly cloudy"), ("clear-night", "clear night"),
                                  ("lightning-rainy", "thunderstorms with rain"), ("sunny", "sunny"),
                                  ("snowy-rainy", "sleet"), ("some-new-one", "some new one")):
            with self.subTest(condition=condition):
                self.assertEqual(Entity("weather.home", "Home", condition).state_summary(), spoken)

    def test_weather_with_readings_keeps_them(self) -> None:
        entity = Entity("weather.home", "Home", "partlycloudy", attributes={"humidity": 40})
        self.assertEqual(entity.state_summary(), "partly cloudy, humidity 40 percent")


if __name__ == "__main__":
    unittest.main()
