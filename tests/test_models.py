import unittest
from datetime import datetime, timedelta, timezone

from accessible_ha.demo import DemoEntityController
from accessible_ha.models import (
    ActivityEntry,
    Entity,
    EntityCollection,
    MEDIA_FEATURE_PAUSE,
    domain_view_label,
    sort_activity,
)


class EntityTests(unittest.TestCase):
    def test_light_description_reports_brightness_as_percentage(self) -> None:
        entity = Entity("light.desk", "Desk light", "on", attributes={"brightness": 128})
        self.assertEqual(entity.spoken_label(), "Desk light, on, brightness 50 percent")

    def test_entity_search_includes_area_and_state(self) -> None:
        collection = EntityCollection(
            [Entity("switch.fan", "Fan", "off", area="Bedroom"), Entity("light.desk", "Desk", "on")]
        )
        self.assertEqual(collection.search("bedroom off")[0].entity_id, "switch.fan")

    def test_sensor_without_unit_does_not_speak_none(self) -> None:
        entity = Entity("sensor.last_app", "Pixel 8 last used app", "com.example.app")
        self.assertEqual(entity.spoken_label(), "Pixel 8 last used app, com.example.app")

    def test_null_optional_units_are_not_presented_as_none(self) -> None:
        thermostat = Entity(
            "climate.hall", "Hall thermostat", "heat",
            attributes={"temperature": 20, "temperature_unit": None},
        )
        number = Entity(
            "number.delay", "Delay", "5",
            attributes={"unit_of_measurement": None},
        )
        self.assertEqual(thermostat.state_summary(), "heat, target 20 degrees")
        self.assertEqual(number.adjustable_controls()[0].unit, "")

    def test_weather_summary_includes_available_current_readings(self) -> None:
        entity = Entity(
            "weather.met_office",
            "Met Office",
            "sunny",
            attributes={"temperature": 20, "temperature_unit": "\N{DEGREE SIGN}C", "humidity": 48},
        )
        self.assertEqual(
            entity.spoken_label(),
            "Met Office, sunny, temperature 20 degrees Celsius, humidity 48 percent",
        )

    def test_weather_summary_omits_missing_optional_readings(self) -> None:
        entity = Entity("weather.met_office", "Met Office", "sunny")
        self.assertEqual(entity.spoken_label(), "Met Office, sunny")

    def test_entity_lists_sort_alphabetically(self) -> None:
        collection = EntityCollection(
            [Entity("light.zed", "Zed", "on"), Entity("light.alpha", "Alpha", "off")]
        )
        self.assertEqual([entity.name for entity in collection.all()], ["Alpha", "Zed"])
        self.assertEqual([entity.name for entity in collection.in_domains("light")], ["Alpha", "Zed"])

    def test_automation_actions_are_state_dependent(self) -> None:
        entity = Entity("automation.entry", "Entry", "on")
        self.assertEqual(entity.available_actions()[0], "Disable")

    def test_automation_summary_includes_recent_last_triggered(self) -> None:
        triggered = (datetime.now(timezone.utc) - timedelta(hours=18, minutes=5)).isoformat()
        entity = Entity(
            "automation.entry",
            "Entry",
            "on",
            attributes={"last_triggered": triggered},
        )
        self.assertEqual(entity.spoken_label(), "Entry, enabled, last triggered 18 hours ago")

    def test_script_summary_uses_date_for_older_last_triggered(self) -> None:
        triggered_at = datetime.now(timezone.utc) - timedelta(days=3, hours=1)
        entity = Entity(
            "script.goodnight",
            "Goodnight",
            "off",
            attributes={"last_triggered": triggered_at.isoformat()},
        )
        self.assertIn("last triggered", entity.spoken_label())
        self.assertNotIn("days ago", entity.spoken_label())

    def test_light_offers_brightness_control(self) -> None:
        entity = Entity("light.desk", "Desk light", "on", attributes={"brightness": 128})
        self.assertIn("Set brightness", entity.available_actions())

    def test_light_brightness_action_changes_summary_and_confirms_result(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("light")[0]
        result = controller.perform_action(entity, "Set brightness", 35)
        self.assertEqual(entity.state_summary(), "on, brightness 35 percent")
        self.assertEqual(
            result,
            "Set brightness. Kitchen ceiling light is now on, brightness 35 percent.",
        )

    def test_thermostat_exposes_and_sets_target_temperature(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("climate")[0]
        self.assertIn("Set temperature", entity.available_actions())
        result = controller.perform_action(entity, "Set temperature", 22.5)
        self.assertIn("target 22.5 degrees Celsius", result)

    def test_media_player_exposes_volume_and_input_controls(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("media_player")[0]
        self.assertIn("Set volume", entity.available_actions())
        self.assertIn("Select input", entity.available_actions())
        controller.perform_action(entity, "Select input", "TV")
        result = controller.perform_action(entity, "Set volume", 65)
        self.assertIn("volume 65 percent, input TV", result)

    def test_media_player_summary_includes_current_track_metadata(self) -> None:
        entity = Entity(
            "media_player.spotify",
            "Spotify Kieran Little",
            "playing",
            attributes={
                "media_title": "Road Trips",
                "media_artist": "Drake",
                "media_album_name": "MAID OF HONOUR",
                "source": "Office",
                "volume_level": 1.0,
            },
        )
        self.assertEqual(
            entity.spoken_label(),
            "Spotify Kieran Little, playing, Road Trips by Drake, from MAID OF HONOUR, volume 100 percent, input Office",
        )

    def test_media_player_summary_keeps_input_when_no_track_metadata_exists(self) -> None:
        entity = Entity(
            "media_player.office_mc",
            "Office_MC",
            "playing",
            attributes={"source": "Sonos", "volume_level": 0.2795031055900621},
        )
        self.assertEqual(
            entity.spoken_label(),
            "Office_MC, playing, volume 28 percent, input Sonos",
        )

    def test_media_player_exposes_supported_power_and_transport_controls(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("media_player")[0]
        actions = entity.available_actions()
        self.assertIn("Turn off", actions)
        self.assertIn("Pause", actions)
        self.assertIn("Stop", actions)
        self.assertIn("Previous track", actions)
        self.assertIn("Next track", actions)
        self.assertIn("Mute", actions)
        self.assertEqual(entity.primary_action(), "Turn off")
        self.assertEqual(entity.secondary_control().action, "Set volume")

    def test_media_player_does_not_expose_unsupported_controls(self) -> None:
        entity = Entity(
            "media_player.simple", "Simple speaker", "playing",
            attributes={"supported_features": MEDIA_FEATURE_PAUSE}
        )
        self.assertEqual(
            entity.available_actions(),
            ["Pause", "Add to favourites", "View details"],
        )

    def test_fan_exposes_speed_control(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("fan")[0]
        controller.perform_action(entity, "Set speed", 75)
        self.assertEqual(entity.state_summary(), "on, speed 75 percent")

    def test_toggle_action_returns_confirmation_sentence(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("switch")[0]
        self.assertEqual(
            controller.perform_action(entity, "Turn on"),
            "Action performed. Coffee machine is now on.",
        )

    def test_automation_details_include_configuration(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("automation")[0]
        details = entity.details_text()
        self.assertIn("Hall motion lighting", details)
        self.assertIn("binary_sensor.hall_motion", details)
        self.assertIn("light.turn_on", details)

    def test_script_details_include_sequence(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("script")[0]
        self.assertIn("lock.front_door", entity.details_text())

    def test_available_update_offers_install_action(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("update")[0]
        self.assertIn("update available", entity.state_summary())
        self.assertIn("Install update", entity.available_actions())
        self.assertIn("up to date", controller.perform_action(entity, "Install update"))

    def test_button_offers_press_action_and_confirms_press(self) -> None:
        controller = DemoEntityController()
        entity = controller.entities.in_domains("button")[0]
        self.assertEqual(entity.available_actions()[0], "Press")
        self.assertEqual(
            controller.perform_action(entity, "Press"),
            "Action performed. Restart router pressed.",
        )

    def test_entities_offer_favourite_action(self) -> None:
        entity = Entity("sensor.room", "Room", "21")
        self.assertIn("Add to favourites", entity.available_actions())
        self.assertEqual(entity.primary_action(), "View details")
        self.assertIsNone(entity.secondary_control())
        entity.favorite = True
        self.assertIn("Remove from favourites", entity.available_actions())

    def test_activity_entry_is_readable(self) -> None:
        activity = ActivityEntry("2026-05-26T10:00:00+00:00", "Front door", "changed to unlocked", "lock.front")
        self.assertEqual(
            activity.spoken_label().split(", ", 1)[0],
            "Front door: changed to unlocked",
        )
        self.assertIn("Entity ID: lock.front", activity.details_text())

    def test_activity_is_sorted_newest_first(self) -> None:
        entries = [
            ActivityEntry("2026-05-25T10:00:00+00:00", "Older", "off"),
            ActivityEntry("2026-05-26T10:00:00+00:00", "Newer", "on"),
        ]
        self.assertEqual(sort_activity(entries)[0].name, "Newer")

    def test_domain_views_have_friendly_labels(self) -> None:
        self.assertEqual(domain_view_label("media_player"), "Media players")
        self.assertEqual(domain_view_label("fan"), "Fans")

    def test_domain_view_labels_are_correctly_pluralised(self) -> None:
        expected = {
            "switch": "Switches",
            "proximity": "Proximities",
            "alarm_control_panel": "Alarm control panels",
            "water_heater": "Water heaters",
            "notify": "Notifications",
            "todo": "To-do lists",
            "tts": "Text to speech",
            "sun": "Sun",
            "light": "Lights",
            "day": "Days",
        }
        for domain, label in expected.items():
            with self.subTest(domain=domain):
                self.assertEqual(domain_view_label(domain), label)


class ClimateTests(unittest.TestCase):
    def _range_thermostat(self, **extra) -> Entity:
        attributes = {
            "target_temp_low": 18, "target_temp_high": 22, "current_temperature": 19.5,
            "temperature_unit": "°C", "hvac_modes": ["off", "heat", "cool", "heat_cool"],
            "preset_modes": ["home", "away"], "preset_mode": "home",
            "fan_modes": ["auto", "low"], "fan_mode": "auto", "hvac_action": "heating",
            "supported_features": 2 | 8 | 16 | 128 | 256,
        }
        attributes.update(extra)
        return Entity("climate.hall", "Hall", "heat_cool", attributes=attributes)

    def test_range_thermostat_gets_range_mode_preset_and_fan_controls(self) -> None:
        actions = [c.action for c in self._range_thermostat().adjustable_controls()]
        self.assertEqual(actions, [
            "Set low temperature", "Set high temperature", "Set HVAC mode", "Set preset", "Set fan mode",
        ])

    def test_climate_summary_reports_action_range_and_current(self) -> None:
        self.assertEqual(
            self._range_thermostat().state_summary(),
            "heat cool, heating, target 18 to 22 °C, current 19.5 °C",
        )

    def test_enter_opens_a_control_and_power_is_still_available(self) -> None:
        entity = self._range_thermostat()
        self.assertEqual(entity.primary_action(), "Set low temperature")
        self.assertIn("Turn off", entity.available_actions())
        off = Entity("climate.hall", "Hall", "off", attributes={"supported_features": 128 | 256})
        self.assertIn("Turn on", off.available_actions())
        self.assertNotIn("Turn off", off.available_actions())

    def test_power_actions_respect_supported_features(self) -> None:
        entity = Entity("climate.hall", "Hall", "heat", attributes={"supported_features": 1})
        self.assertNotIn("Turn off", entity.available_actions())

    def test_hvac_mode_control_starts_at_current_mode(self) -> None:
        control = self._range_thermostat().control_for_action("Set HVAC mode")
        self.assertEqual((control.kind, control.value), ("choice", "heat_cool"))


if __name__ == "__main__":
    unittest.main()
