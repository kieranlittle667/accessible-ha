from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import Mock

from accessible_ha.homeassistant.live_controller import (
    MAX_CACHED_ACTIVITY_ENTRIES,
    LiveEntityController,
)
from accessible_ha.models import ActivityEntry, Entity


class LiveEntityControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Mock()
        self.client.entity_areas.return_value = {}
        self.controller = LiveEntityController(self.client)

    def test_refresh_loads_live_entities(self) -> None:
        self.client.states.return_value = [Entity("light.hall", "Hall light", "on")]
        self.assertEqual(self.controller.refresh().all()[0].entity_id, "light.hall")

    def test_activity_loads_live_logbook(self) -> None:
        self.client.logbook.return_value = []
        self.assertEqual(self.controller.activity(), [])
        self.assertEqual(self.controller.activity(), [])
        self.client.logbook.assert_called_once_with()

    def test_activity_can_be_refreshed_explicitly(self) -> None:
        self.client.logbook.return_value = []
        self.controller.activity()
        self.controller.refresh_activity()
        self.assertEqual(self.client.logbook.call_count, 2)

    def test_activity_refresh_requests_only_entries_since_the_newest_cached_event(self) -> None:
        now = datetime.now(timezone.utc)
        older = ActivityEntry((now - timedelta(hours=2)).isoformat(), "Older", "changed")
        newer = ActivityEntry((now - timedelta(hours=1)).isoformat(), "Newer", "changed")
        self.client.logbook.side_effect = [[older], [newer, older]]

        self.controller.activity()
        activity = self.controller.refresh_activity()

        self.client.logbook.assert_called_with(older.when)
        self.assertEqual(activity, [newer, older])

    def test_full_activity_refresh_does_not_merge_stale_entries(self) -> None:
        stale = ActivityEntry("2026-08-01T10:00:00+00:00", "Stale", "changed")
        current = ActivityEntry("2026-08-02T10:00:00+00:00", "Current", "changed")
        self.client.logbook.side_effect = [[stale], [current]]
        self.controller.activity()

        activity = self.controller.refresh_activity(full=True)

        self.client.logbook.assert_called_with()
        self.assertEqual(activity, [current])

    def test_activity_cache_is_bounded_to_protect_long_running_sessions(self) -> None:
        self.client.logbook.return_value = [
            ActivityEntry(
                f"2026-08-02T10:{index // 60:02d}:{index % 60:02d}+00:00",
                str(index),
                "changed",
            )
            for index in range(MAX_CACHED_ACTIVITY_ENTRIES + 50)
        ]

        activity = self.controller.activity()

        self.assertEqual(len(activity), MAX_CACHED_ACTIVITY_ENTRIES)

    def test_light_brightness_maps_to_service_data(self) -> None:
        entity = Entity("light.hall", "Hall light", "on", attributes={"brightness": 128})
        result = self.controller.perform_action(entity, "Set brightness", 40)
        self.client.call_service.assert_called_once_with(
            "light", "turn_on", "light.hall", {"brightness_pct": 40}
        )
        self.assertEqual(result, "Set brightness sent. Hall light.")

    def test_media_input_maps_to_select_source(self) -> None:
        entity = Entity(
            "media_player.tv",
            "TV",
            "playing",
            attributes={"source": "TV", "source_list": ["TV", "HDMI"]},
        )
        self.controller.perform_action(entity, "Select input", "HDMI")
        self.client.call_service.assert_called_once_with(
            "media_player", "select_source", "media_player.tv", {"source": "HDMI"}
        )

    def test_media_power_and_transport_map_to_services(self) -> None:
        entity = Entity("media_player.tv", "TV", "playing")
        self.controller.perform_action(entity, "Turn off")
        self.client.call_service.assert_called_once_with(
            "media_player", "turn_off", "media_player.tv", None
        )
        self.client.reset_mock()
        self.controller.perform_action(entity, "Pause")
        self.client.call_service.assert_called_once_with(
            "media_player", "media_pause", "media_player.tv", None
        )

    def test_media_mute_maps_to_boolean_service_data(self) -> None:
        entity = Entity("media_player.tv", "TV", "playing")
        self.controller.perform_action(entity, "Mute")
        self.client.call_service.assert_called_once_with(
            "media_player", "volume_mute", "media_player.tv", {"is_volume_muted": True}
        )

    def test_update_install_maps_to_update_service(self) -> None:
        entity = Entity("update.core", "Core update", "on")
        self.controller.perform_action(entity, "Install update")
        self.client.call_service.assert_called_once_with(
            "update", "install", "update.core", None
        )

    def test_button_press_maps_to_press_service(self) -> None:
        entity = Entity("button.restart_router", "Restart router", "unknown")
        self.controller.perform_action(entity, "Press")
        self.client.call_service.assert_called_once_with(
            "button", "press", "button.restart_router", None
        )


if __name__ == "__main__":
    unittest.main()
