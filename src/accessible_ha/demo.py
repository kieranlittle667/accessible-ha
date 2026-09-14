"""Offline content and actions used while the accessible UX is developed."""

from __future__ import annotations

from accessible_ha.models import ActivityEntry, Entity, EntityCollection


class DemoEntityController:
    """An in-memory controller with the same action shape as a live client."""

    def __init__(self) -> None:
        self.entities = EntityCollection(
            [
                Entity(
                    "light.kitchen_ceiling",
                    "Kitchen ceiling light",
                    "on",
                    "Kitchen",
                    {"brightness": 179},
                    True,
                ),
                Entity("switch.coffee_machine", "Coffee machine", "off", "Kitchen", favorite=True),
                Entity("button.restart_router", "Restart router", "unknown", "Office"),
                Entity(
                    "sensor.living_room_temperature",
                    "Living room temperature",
                    "21.4",
                    "Living Room",
                    {"unit_of_measurement": "degrees Celsius"},
                    True,
                ),
                Entity("light.living_room_lamp", "Living room lamp", "off", "Living Room"),
                Entity(
                    "climate.hall_thermostat",
                    "Hall thermostat",
                    "heat",
                    "Hallway",
                    {
                        "temperature": 20.5,
                        "current_temperature": 19.5,
                        "min_temp": 7,
                        "max_temp": 30,
                        "target_temp_step": 0.5,
                        "temperature_unit": "degrees Celsius",
                    },
                    True,
                ),
                Entity(
                    "media_player.living_room_speaker",
                    "Living room speaker",
                    "playing",
                    "Living Room",
                    {
                        "volume_level": 0.35,
                        "source": "Radio",
                        "source_list": ["Radio", "TV", "Bluetooth"],
                        "supported_features": 1 | 4 | 8 | 16 | 32 | 256 | 4096 | 2048 | 16384,
                        "is_volume_muted": False,
                    },
                    True,
                ),
                Entity("fan.bedroom", "Bedroom fan", "on", "Bedroom", {"percentage": 40}),
                Entity("lock.front_door", "Front door", "locked", "Entrance", favorite=True),
                Entity("scene.goodnight", "Goodnight", "ready", "Whole Home", favorite=True),
                Entity(
                    "script.leave_home",
                    "Leave home",
                    "ready",
                    "Whole Home",
                    {
                        "description": "Turn off downstairs lights and lock the front door.",
                        "mode": "single",
                        "sequence": [
                            {"service": "light.turn_off", "target": {"area_id": "downstairs"}},
                            {"service": "lock.lock", "target": {"entity_id": "lock.front_door"}},
                        ],
                    },
                ),
                Entity(
                    "automation.hall_motion",
                    "Hall motion lighting",
                    "on",
                    "Hallway",
                    {
                        "description": "Turn on the hall light when motion is detected after dark.",
                        "trigger": [
                            {
                                "platform": "state",
                                "entity_id": "binary_sensor.hall_motion",
                                "to": "on",
                            }
                        ],
                        "condition": [{"condition": "sun", "after": "sunset"}],
                        "action": [
                            {
                                "service": "light.turn_on",
                                "target": {"entity_id": "light.hall"},
                            }
                        ],
                    },
                ),
                Entity(
                    "update.home_assistant_core",
                    "Home Assistant Core update",
                    "on",
                    "System",
                    {"installed_version": "2026.5.1", "latest_version": "2026.5.3"},
                ),
            ]
        )

    def refresh(self) -> EntityCollection:
        return self.entities

    def activity(self) -> list[ActivityEntry]:
        return [
            ActivityEntry(
                "2026-05-26T08:15:00+01:00",
                "Hall motion lighting",
                "triggered and turned on Hall light",
                "automation.hall_motion",
                "automation",
            ),
            ActivityEntry(
                "2026-05-26T07:43:00+01:00",
                "Front door",
                "changed to locked",
                "lock.front_door",
                "lock",
            ),
            ActivityEntry(
                "2026-05-25T22:31:00+01:00",
                "Goodnight",
                "activated",
                "scene.goodnight",
                "scene",
            ),
        ]

    def perform_action(
        self, entity: Entity, action: str, value: float | str | None = None
    ) -> str:
        if action == "Turn on":
            entity.state = "on"
        elif action == "Turn off":
            entity.state = "off"
        elif action == "Play":
            entity.state = "playing"
        elif action == "Pause":
            entity.state = "paused"
        elif action == "Stop":
            entity.state = "idle"
        elif action in {"Next track", "Previous track"}:
            return f"Action performed. {entity.name}: {action.lower()}."
        elif action == "Mute":
            entity.attributes["is_volume_muted"] = True
            return f"Action performed. {entity.name} muted."
        elif action == "Unmute":
            entity.attributes["is_volume_muted"] = False
            return f"Action performed. {entity.name} unmuted."
        elif entity.control_for_action(action) is not None:
            if value is None:
                raise ValueError("A value is required for this action.")
            entity.set_adjustable_value(action, value)
            return f"{action}. {entity.name} is now {entity.state_summary()}."
        elif action == "Lock":
            entity.state = "locked"
        elif action == "Unlock":
            entity.state = "unlocked"
        elif action in {"Open", "Close"}:
            entity.state = "open" if action == "Open" else "closed"
            entity.attributes["current_position"] = 100 if action == "Open" else 0
        elif action == "Stop cover":
            entity.state = "open" if entity.attributes.get("current_position", 0) else "closed"
        elif action == "Enable":
            entity.state = "on"
        elif action == "Disable":
            entity.state = "off"
        elif action in {"Activate", "Run"}:
            return f"Action performed. {entity.name} activated."
        elif action == "Install update":
            entity.state = "off"
            entity.attributes["installed_version"] = entity.attributes.get("latest_version")
            return f"Update installed. {entity.name} is up to date."
        elif action == "Press":
            return f"Action performed. {entity.name} pressed."
        elif action == "View details":
            return entity.details_text()
        return f"Action performed. {entity.name} is now {entity.state_summary()}."


class BlankEntityController:
    """Empty controller used before the user connects to Home Assistant."""

    def __init__(self) -> None:
        self.entities = EntityCollection([])

    def refresh(self) -> EntityCollection:
        return self.entities

    def activity(self) -> list[ActivityEntry]:
        return []

    def perform_action(
        self, entity: Entity, action: str, value: float | str | None = None
    ) -> str:
        raise ValueError("Connect to Home Assistant before controlling entities.")
