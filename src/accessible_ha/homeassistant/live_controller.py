"""Live Home Assistant entity loading and supported service actions."""

from __future__ import annotations

from accessible_ha.homeassistant.rest_client import HomeAssistantRestClient
from accessible_ha.models import ActivityEntry, Entity, EntityCollection, sort_activity


MAX_CACHED_ACTIVITY_ENTRIES = 2_000


class LiveEntityController:
    def __init__(self, client: HomeAssistantRestClient) -> None:
        self.client = client
        self.entities = EntityCollection([])
        self._activity: list[ActivityEntry] | None = None

    def refresh(self) -> EntityCollection:
        self.entities = EntityCollection(self.client.states())
        return self.entities

    def cached_entities(self) -> EntityCollection:
        return self.entities

    def activity(self) -> list[ActivityEntry]:
        if self._activity is None:
            self._activity = self._bounded_activity(self.client.logbook())
        return list(self._activity)

    def refresh_activity(self, *, full: bool = False) -> list[ActivityEntry]:
        newest_timestamp = None if full else self._newest_activity_timestamp()
        fresh = (
            self.client.logbook(newest_timestamp)
            if newest_timestamp
            else self.client.logbook()
        )
        existing = [] if full or self._activity is None else self._activity
        self._activity = self._bounded_activity([*fresh, *existing])
        return list(self._activity)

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
            "Press": ("button", "press", None),
            "Play": ("media_player", "media_play", None),
            "Pause": ("media_player", "media_pause", None),
            "Stop": ("media_player", "media_stop", None),
            "Previous track": ("media_player", "media_previous_track", None),
            "Next track": ("media_player", "media_next_track", None),
            "Mute": ("media_player", "volume_mute", {"is_volume_muted": True}),
            "Unmute": ("media_player", "volume_mute", {"is_volume_muted": False}),
        }
        if action in mapping:
            return mapping[action]
        if value is None:
            raise ValueError(f"Action requires a value: {action}")
        if action == "Set brightness":
            return "light", "turn_on", {"brightness_pct": round(float(value))}
        if action == "Set temperature":
            return "climate", "set_temperature", {"temperature": float(value)}
        if action == "Set volume":
            return "media_player", "volume_set", {"volume_level": float(value) / 100}
        if action == "Select input":
            return "media_player", "select_source", {"source": str(value)}
        if action == "Set speed":
            return "fan", "set_percentage", {"percentage": round(float(value))}
        if action == "Set position":
            return "cover", "set_cover_position", {"position": round(float(value))}
        if action == "Set value":
            return "input_number", "set_value", {"value": float(value)}
        if action == "Choose option":
            return "select", "select_option", {"option": str(value)}
        raise ValueError(f"Unsupported live action: {action}")
