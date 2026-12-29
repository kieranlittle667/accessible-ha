"""Live Home Assistant entity loading and supported service actions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import threading
import time

from accessible_ha.homeassistant.rest_client import (
    HomeAssistantRequestError, HomeAssistantRestClient, entity_from_state,
)
from accessible_ha.models import ActivityEntry, Entity, EntityCollection, sort_activity


MAX_CACHED_ACTIVITY_ENTRIES = 2_000


class LiveEntityController:
    def __init__(self, client: HomeAssistantRestClient) -> None:
        self.client = client
        self.entities = EntityCollection([])
        self._activity: list[ActivityEntry] | None = None
        self._areas: dict[str, str] = {}
        self._areas_checked_at: float | None = None
        self.area_error: str | None = None
        # Refreshes run on worker threads while pushed changes arrive on the UI thread.
        self._lock = threading.Lock()
        self._changes_during_refresh: list[list[tuple[str, object]]] = []

    def refresh(self) -> EntityCollection:
        changes: list[tuple[str, object]] = []
        with self._lock:
            self._changes_during_refresh.append(changes)
        try:
            collection = self._load_entities()
            with self._lock:
                # The answer may predate changes pushed while it was on its way.
                for entity_id, new_state in changes:
                    self._apply_change(collection, entity_id, new_state)
                self.entities = collection
            return collection
        finally:
            with self._lock:
                self._changes_during_refresh = [
                    other for other in self._changes_during_refresh if other is not changes
                ]

    def _load_entities(self) -> EntityCollection:
        entities = self.client.states()
        if self._areas_checked_at is None or time.monotonic() - self._areas_checked_at >= 60:
            try:
                self._areas = self.client.entity_areas()
                self.area_error = None
            except HomeAssistantRequestError as error:
                # Registry access can be restricted; states remain usable.
                self.area_error = str(error)
            self._areas_checked_at = time.monotonic()
        for entity in entities:
            self._add_registry_details(entity)
        return EntityCollection(entities)

    def _add_registry_details(self, entity: Entity) -> None:
        hidden = getattr(self.client, "hidden_entity_ids", set())
        categories = getattr(self.client, "entity_categories", {})
        hidden = hidden if isinstance(hidden, (set, frozenset)) else set()
        categories = categories if isinstance(categories, dict) else {}
        entity.area = self._areas.get(entity.entity_id, "Unassigned")
        entity.hidden = entity.entity_id in hidden
        entity.category = str(categories.get(entity.entity_id, ""))

    def apply_state_change(self, entity_id: str, new_state: object) -> bool:
        """Apply one pushed state_changed event; True if the entity list gained or lost an entry."""
        with self._lock:
            for changes in self._changes_during_refresh:
                changes.append((entity_id, new_state))
            return self._apply_change(self.entities, entity_id, new_state)

    def _apply_change(self, entities: EntityCollection, entity_id: str, new_state: object) -> bool:
        if new_state is None:
            return entities.remove(entity_id)
        entity = entity_from_state(new_state)
        if entity is None:
            return False
        previous = entities.get(entity_id)
        if previous is None:
            self._add_registry_details(entity)
        else:
            entity.area, entity.favorite = previous.area, previous.favorite
            entity.hidden, entity.category = previous.hidden, previous.category
        return entities.upsert(entity)

    def cached_entities(self) -> EntityCollection:
        return self.entities

    def cached_activity(self) -> list[ActivityEntry]:
        return list(self._activity or [])

    def activity(self) -> list[ActivityEntry]:
        if self._activity is None:
            self._activity = self._bounded_activity(self.client.logbook())
        return list(self._activity)

    def refresh_activity(self, *, full: bool = False) -> list[ActivityEntry]:
        newest_timestamp = None if full else self._activity_request_start()
        fresh = (
            self.client.logbook(newest_timestamp)
            if newest_timestamp
            else self.client.logbook()
        )
        existing = [] if full or self._activity is None else self._activity
        self._activity = self._bounded_activity([*fresh, *existing])
        return list(self._activity)

    def _activity_request_start(self) -> str | None:
        """Where to resume the Logbook, at most a day ago.

        Home Assistant answers with one day of activity from this time, so resuming from
        anything older, after the computer has slept say, would never reach the present.
        """
        newest = self._newest_activity_timestamp()
        try:
            started = datetime.fromisoformat(newest or "")
            earliest = datetime.now(timezone.utc) - timedelta(days=1)
            return newest if started >= earliest else earliest.isoformat()
        except (TypeError, ValueError):
            return newest

    def _newest_activity_timestamp(self) -> str | None:
        if not self._activity:
            return None
        return next(
            (entry.when for entry in sort_activity(self._activity) if "T" in entry.when),
            None,
        )

    @staticmethod
    def _bounded_activity(entries: list[ActivityEntry]) -> list[ActivityEntry]:
        unique: list[ActivityEntry] = []
        seen: set[tuple[str, str, str, str]] = set()
        for entry in sort_activity(entries):
            key = (entry.when, entry.entity_id, entry.name, entry.message)
            if key in seen:
                continue
            seen.add(key)
            unique.append(entry)
            if len(unique) == MAX_CACHED_ACTIVITY_ENTRIES:
                break
        return unique

    def perform_action(
        self, entity: Entity, action: str, value: float | str | None = None
    ) -> str:
        domain, service, data = self._service_for_action(entity, action, value)
        self.client.call_service(domain, service, entity.entity_id, data)
        return f"{action} sent. {entity.name}."

    def _service_for_action(
        self, entity: Entity, action: str, value: float | str | None
    ) -> tuple[str, str, dict[str, object] | None]:
        mapping = {
            "Turn on": (entity.domain, "turn_on", None),
            "Turn off": (entity.domain, "turn_off", None),
            "Lock": ("lock", "lock", None),
            "Unlock": ("lock", "unlock", None),
            "Enable": ("automation", "turn_on", None),
            "Disable": ("automation", "turn_off", None),
            "Activate": (entity.domain, "turn_on", None),
            "Run": ("automation", "trigger", None),
            "Install update": ("update", "install", None),
            "Press": (entity.domain, "press", None),
            "Open": ("cover", "open_cover", None),
            "Close": ("cover", "close_cover", None),
            "Stop cover": ("cover", "stop_cover", None),
            "Play": ("media_player", "media_play", None),
            "Pause": ("media_player", "media_pause", None),
            "Stop": ("media_player", "media_stop", None),
            "Previous track": ("media_player", "media_previous_track", None),
            "Next track": ("media_player", "media_next_track", None),
            "Mute": ("media_player", "volume_mute", {"is_volume_muted": True}),
            "Unmute": ("media_player", "volume_mute", {"is_volume_muted": False}),
            "Open latch": ("lock", "open", None),
            "Start oscillating": ("fan", "oscillate", {"oscillating": True}),
            "Stop oscillating": ("fan", "oscillate", {"oscillating": False}),
            "Open valve": ("valve", "open_valve", None),
            "Close valve": ("valve", "close_valve", None),
            "Stop valve": ("valve", "stop_valve", None),
            "Start cleaning": ("vacuum", "start", None),
            "Pause cleaning": ("vacuum", "pause", None),
            "Stop cleaning": ("vacuum", "stop", None),
            "Return to dock": (entity.domain, "return_to_base" if entity.domain == "vacuum" else "dock", None),
            "Locate": ("vacuum", "locate", None),
            "Start mowing": ("lawn_mower", "start_mowing", None),
            "Pause mowing": ("lawn_mower", "pause", None),
            "Arm home": ("alarm_control_panel", "alarm_arm_home", None),
            "Arm away": ("alarm_control_panel", "alarm_arm_away", None),
            "Arm night": ("alarm_control_panel", "alarm_arm_night", None),
            "Disarm": ("alarm_control_panel", "alarm_disarm", None),

            "Turn shuffle on": ("media_player", "shuffle_set", {"shuffle": True}),
            "Turn shuffle off": ("media_player", "shuffle_set", {"shuffle": False}),
        }
        if action in {"Arm home", "Arm away", "Arm night", "Disarm"} and value:
            domain, service, _ = mapping[action]
            return domain, service, {"code": str(value)}
        if action in mapping:
            return mapping[action]
        if value is None:
            raise ValueError(f"Action requires a value: {action}")
        if action == "Set brightness":
            return "light", "turn_on", {"brightness_pct": round(float(value))}
        if action == "Set temperature":
            return "climate", "set_temperature", {"temperature": float(value)}
        if action in {"Set low temperature", "Set high temperature"}:
            # Home Assistant wants both. One that isn't reported goes to the end of the range.
            controls = {name: entity.control_for_action(name) for name in ("Set low temperature", "Set high temperature")}
            if None in controls.values():
                raise ValueError(f"{entity.name} does not report a temperature range.")
            low, high = (
                float(value) if name == action else float(control.value) for name, control in controls.items())
            if low > high:
                raise ValueError("The lowest temperature cannot be above the highest.")
            return "climate", "set_temperature", {
                "target_temp_low": float(low), "target_temp_high": float(high),
            }
        if action == "Set HVAC mode":
            return "climate", "set_hvac_mode", {"hvac_mode": str(value)}
        if action == "Set preset":
            return "climate", "set_preset_mode", {"preset_mode": str(value)}
        if action == "Set fan mode":
            return "climate", "set_fan_mode", {"fan_mode": str(value)}
        if action == "Set volume":
            return "media_player", "volume_set", {"volume_level": float(value) / 100}
        if action == "Set sound mode":
            return "media_player", "select_sound_mode", {"sound_mode": str(value)}
        if action == "Set repeat":
            return "media_player", "repeat_set", {"repeat": str(value)}
        if action == "Select input":
            return "media_player", "select_source", {"source": str(value)}
        if action == "Set colour temperature":
            return "light", "turn_on", {"color_temp_kelvin": round(float(value))}
        if action == "Set effect":
            return "light", "turn_on", {"effect": str(value)}
        if action == "Set fan preset":
            return "fan", "set_preset_mode", {"preset_mode": str(value)}
        if action == "Set valve position":
            return "valve", "set_valve_position", {"position": round(float(value))}
        if action == "Set cleaning power":
            return "vacuum", "set_fan_speed", {"fan_speed": str(value)}
        if action == "Set humidity":
            return "humidifier", "set_humidity", {"humidity": round(float(value))}
        if action == "Set humidifier mode":
            return "humidifier", "set_mode", {"mode": str(value)}
        if action == "Set water temperature":
            return "water_heater", "set_temperature", {"temperature": float(value)}
        if action == "Set operation mode":
            return "water_heater", "set_operation_mode", {"operation_mode": str(value)}
        if action == "Set text":
            return entity.domain, "set_value", {"value": str(value)}
        if action == "Set speed":
            return "fan", "set_percentage", {"percentage": round(float(value))}
        if action == "Set position":
            return "cover", "set_cover_position", {"position": round(float(value))}
        if action == "Set value":
            return entity.domain, "set_value", {"value": float(value)}
        if action == "Choose option":
            return entity.domain, "select_option", {"option": str(value)}
        raise ValueError(f"Unsupported live action: {action}")
