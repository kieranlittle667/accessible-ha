"""Models used by both Home Assistant transports and native presentation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
from typing import Any, Iterable


CLIMATE_FEATURE_TARGET_TEMPERATURE = 1
CLIMATE_FEATURE_TARGET_RANGE = 2
CLIMATE_FEATURE_TURN_OFF = 128
CLIMATE_FEATURE_TURN_ON = 256
FAN_FEATURE_SET_SPEED = 1
WATER_HEATER_FEATURE_TARGET_TEMPERATURE = 1
MEDIA_FEATURE_PAUSE = 1
MEDIA_FEATURE_VOLUME_SET = 4
MEDIA_FEATURE_VOLUME_MUTE = 8
MEDIA_FEATURE_PREVIOUS_TRACK = 16
MEDIA_FEATURE_NEXT_TRACK = 32
MEDIA_FEATURE_TURN_ON = 128
MEDIA_FEATURE_TURN_OFF = 256
MEDIA_FEATURE_PLAY = 16_384
MEDIA_FEATURE_STOP = 4_096
MEDIA_FEATURE_SELECT_SOURCE = 2_048
MEDIA_FEATURE_SHUFFLE_SET = 32_768
MEDIA_FEATURE_SELECT_SOUND_MODE = 65_536
MEDIA_FEATURE_REPEAT_SET = 262_144


@dataclass(frozen=True, slots=True)
class AdjustableControl:
    action: str
    label: str
    kind: str
    value: float | str
    minimum: float | None = None
    maximum: float | None = None
    step: float = 1
    unit: str = ""
    choices: tuple[str, ...] = ()
    reported: bool = True  # False if there's no current value, so value is only somewhere to start


@dataclass(slots=True)
class Entity:
    entity_id: str
    name: str
    state: str
    area: str = "Unassigned"
    attributes: dict[str, Any] = field(default_factory=dict)
    favorite: bool = False
    # Set from the entity registry: hidden by the user, or a config/diagnostic entity.
    hidden: bool = False
    category: str = ""

    @property
    def is_background(self) -> bool:
        return self.hidden or bool(self.category)

    @property
    def domain(self) -> str:
        return self.entity_id.partition(".")[0]

    def brightness_percentage(self) -> int | None:
        brightness = self.attributes.get("brightness")
        if self.domain != "light" or not isinstance(brightness, (int, float)):
            return None
        # The dimmest settings round to 0, which would read as off.
        return max(1, round(float(brightness) / 255 * 100)) if brightness else 0

    def set_brightness_percentage(self, percentage: int) -> None:
        if self.domain != "light":
            raise ValueError("Only a light can have brightness adjusted.")
        clamped = max(1, min(100, percentage))
        self.attributes["brightness"] = round(clamped / 100 * 255)
        self.state = "on"

    def adjustable_controls(self) -> list[AdjustableControl]:
        controls: list[AdjustableControl] = []
        if self.state == "unavailable":
            return controls
        color_modes = self.attributes.get("supported_color_modes") or []
        if self.domain == "light" and (
            isinstance(self.attributes.get("brightness"), (int, float))
            or isinstance(color_modes, (list, tuple))
            and bool(set(color_modes) - {"onoff", "unknown"})
        ):
            controls.append(
                AdjustableControl(
                    "Set brightness",
                    "Brightness percentage",
                    "number",
                    self.brightness_percentage() or 100,
                    1,
                    100,
                    unit="percent",
                )
            )
        if self.domain == "climate":
            controls.extend(self._climate_controls())
        if self.domain == "media_player":
            volume = self.attributes.get("volume_level")
            reported = isinstance(volume, (int, float))
            if self._can_set(MEDIA_FEATURE_VOLUME_SET, reported):
                controls.append(
                    AdjustableControl(
                        "Set volume", "Volume percentage", "number", round(volume * 100) if reported else 0, 0, 100,
                        unit="percent", reported=reported,
                    )
                )
            sources = self.attributes.get("source_list")
            if (
                isinstance(sources, (list, tuple))
                and sources
                and self.supports_media_feature(MEDIA_FEATURE_SELECT_SOURCE)
            ):
                controls.append(
                    AdjustableControl(
                        "Select input",
                        "Input source",
                        "choice",
                        str(self.attributes.get("source", sources[0])),
                        choices=tuple(str(source) for source in sources),
                    )
                )
        if self.domain == "media_player":
            modes = self.attributes.get("sound_mode_list")
            if (isinstance(modes, (list, tuple)) and modes
                    and self.supports_media_feature(MEDIA_FEATURE_SELECT_SOUND_MODE)):
                controls.append(AdjustableControl(
                    "Set sound mode", "Sound mode", "choice",
                    str(self.attributes.get("sound_mode") or modes[0]),
                    choices=tuple(str(mode) for mode in modes),
                ))
            if self.supports_media_feature(MEDIA_FEATURE_REPEAT_SET):
                controls.append(AdjustableControl(
                    "Set repeat", "Repeat", "choice", str(self.attributes.get("repeat") or "off"),
                    choices=("off", "all", "one"),
                ))
        if self.domain == "fan":
            speed = self.attributes.get("percentage")
            reported = isinstance(speed, (int, float))
            if reported or self._has_feature(FAN_FEATURE_SET_SPEED):
                if not reported:
                    # The lowest speed, as 0 would turn the fan off.
                    speed = max(1, int(self._number("percentage_step", 1)))
                controls.append(
                    AdjustableControl(
                        "Set speed", "Speed percentage", "number", float(speed), 0, 100,
                        unit="percent", reported=reported,
                    )
                )
        if self.domain == "cover":
            controls.extend(self._position_control("Set position"))
        if self.domain in {"input_number", "number"}:
            minimum = float(self.attributes.get("min", 0))
            try:
                value, reported = float(self.state), True
            except ValueError:
                value, reported = minimum, False
            controls.append(
                AdjustableControl(
                    "Set value",
                    "Value",
                    "number",
                    value,
                    minimum,
                    float(self.attributes.get("max", 100)),
                    float(self.attributes.get("step", 1)),
                    str(self.attributes.get("unit_of_measurement") or ""),
                    reported=reported,
                )
            )
        if self.domain in {"select", "input_select"}:
            options = self.attributes.get("options")
            if isinstance(options, (list, tuple)) and options:
                controls.append(
                    AdjustableControl(
                        "Choose option", "Option", "choice", self.state,
                        choices=tuple(str(option) for option in options)
                    )
                )
        controls.extend(self._additional_controls())
        return controls

    def _climate_controls(self) -> list[AdjustableControl]:
        attributes = self.attributes
        unit = str(attributes.get("temperature_unit") or "degrees")
        minimum = float(attributes.get("min_temp", 7))
        maximum = float(attributes.get("max_temp", 35))
        step = float(attributes.get("target_temp_step", 0.5))
        controls: list[AdjustableControl] = []
        # A thermostat with both kinds of target only reports the kind its mode uses.
        # If it reports neither, which is usual when it's off, offer every kind it supports.
        none_reported = not any(
            isinstance(attributes.get(key), (int, float))
            for key in ("temperature", "target_temp_low", "target_temp_high"))
        for action, label, key, feature, start in (
            ("Set temperature", "Target temperature", "temperature", CLIMATE_FEATURE_TARGET_TEMPERATURE,
             self._start_from("current_temperature", minimum, maximum)),
            ("Set low temperature", "Lowest temperature to hold", "target_temp_low",
             CLIMATE_FEATURE_TARGET_RANGE, minimum),
            ("Set high temperature", "Highest temperature to hold", "target_temp_high",
             CLIMATE_FEATURE_TARGET_RANGE, maximum),
        ):
            reported = isinstance(attributes.get(key), (int, float))
            if reported or none_reported and self._has_feature(feature):
                controls.append(AdjustableControl(
                    action, label, "number", float(attributes[key]) if reported else start,
                    minimum, maximum, step, unit, reported=reported,
                ))
        for action, label, options_key, current_key in (
            ("Set HVAC mode", "Heating and cooling mode", "hvac_modes", None),
            ("Set preset", "Preset", "preset_modes", "preset_mode"),
            ("Set fan mode", "Fan mode", "fan_modes", "fan_mode"),
        ):
            options = attributes.get(options_key)
            if isinstance(options, (list, tuple)) and options:
                current = self.state if current_key is None else attributes.get(current_key)
                controls.append(AdjustableControl(
                    action, label, "choice", str(current or options[0]),
                    choices=tuple(str(option) for option in options),
                ))
        return controls

    def _has_feature(self, flag: int) -> bool:
        """Strict feature test: a missing bitmask means the feature is absent."""
        features = self.attributes.get("supported_features")
        return isinstance(features, int) and bool(features & flag)

    def _can_set(self, flag: int, reported: bool) -> bool:
        """Whether a value can be set. Without a current one, Home Assistant has to say so."""
        return self.supports_feature(flag) if reported else self._has_feature(flag)

    def _number(self, key: str, default: float) -> float:
        value = self.attributes.get(key)
        return float(value) if isinstance(value, (int, float)) else default

    def _start_from(self, key: str, minimum: float, maximum: float) -> float:
        """Where to start a target that isn't reported: what's measured now, or the minimum."""
        return max(minimum, min(maximum, self._number(key, minimum)))

    def _position_control(self, action: str) -> list[AdjustableControl]:
        position = self.attributes.get("current_position")
        reported = isinstance(position, (int, float))
        if not self._can_set(4, reported):
            return []
        if not reported:
            position = {"open": 100, "closed": 0}.get(self.state, 50)
        return [AdjustableControl(
            action, "Open percentage", "number", float(position), 0, 100, unit="percent", reported=reported)]

    def _additional_controls(self) -> list[AdjustableControl]:
        a = self.attributes
        controls: list[AdjustableControl] = []

        def choice(action: str, label: str, options_key: str, current) -> None:
            options = a.get(options_key)
            if isinstance(options, (list, tuple)) and options:
                controls.append(AdjustableControl(
                    action, label, "choice", str(current or options[0]),
                    choices=tuple(str(option) for option in options),
                ))

        if self.domain == "light":
            modes = a.get("supported_color_modes") or []
            low, high = a.get("min_color_temp_kelvin"), a.get("max_color_temp_kelvin")
            if (isinstance(modes, (list, tuple)) and "color_temp" in modes
                    and isinstance(low, (int, float)) and isinstance(high, (int, float))):
                current = a.get("color_temp_kelvin")
                controls.append(AdjustableControl(
                    "Set colour temperature", "Colour temperature", "number",
                    float(current) if isinstance(current, (int, float)) else float(low),
                    float(low), float(high), 50, "kelvin",
                ))
            choice("Set effect", "Effect", "effect_list", a.get("effect"))
        elif self.domain == "fan":
            choice("Set fan preset", "Preset", "preset_modes", a.get("preset_mode"))
        elif self.domain == "valve" and self._has_feature(4):
            controls.extend(self._position_control("Set valve position"))
        elif self.domain == "vacuum":
            choice("Set cleaning power", "Cleaning power", "fan_speed_list", a.get("fan_speed"))
        elif self.domain == "humidifier":
            # Every humidifier has a target, so there's no feature to check.
            target = a.get("humidity")
            reported = isinstance(target, (int, float))
            minimum, maximum = float(a.get("min_humidity", 0)), float(a.get("max_humidity", 100))
            controls.append(AdjustableControl(
                "Set humidity", "Target humidity", "number",
                float(target) if reported else self._start_from("current_humidity", minimum, maximum),
                minimum, maximum, unit="percent", reported=reported))
            choice("Set humidifier mode", "Mode", "available_modes", a.get("mode"))
        elif self.domain == "water_heater":
            target = a.get("temperature")
            reported = isinstance(target, (int, float))
            if reported or self._has_feature(WATER_HEATER_FEATURE_TARGET_TEMPERATURE):
                minimum, maximum = float(a.get("min_temp", 30)), float(a.get("max_temp", 70))
                controls.append(AdjustableControl(
                    "Set water temperature", "Target temperature", "number",
                    float(target) if reported else self._start_from("current_temperature", minimum, maximum),
                    minimum, maximum, 1, str(a.get("temperature_unit") or "degrees"), reported=reported))
            choice("Set operation mode", "Operation mode", "operation_list", a.get("operation_mode"))
        elif self.domain in {"text", "input_text"}:
            text = "" if self.state == "unknown" else self.state
            controls.append(AdjustableControl("Set text", "Text", "text", text))
        elif self.domain == "alarm_control_panel" and self._alarm_needs_code():
            if self.state.startswith("armed") or self.state in {"triggered", "pending", "arming"}:
                controls.append(AdjustableControl("Disarm", "Code", "code", ""))
            else:
                for action, flag in self._ALARM_ARMING:
                    if self._has_feature(flag):
                        controls.append(AdjustableControl(action, "Code", "code", ""))
        return controls

    _ALARM_ARMING = (("Arm home", 1), ("Arm away", 2), ("Arm night", 4))

    def _alarm_needs_code(self) -> bool:
        return self.attributes.get("code_format") is not None

    def _additional_actions(self) -> list[str] | None:
        """Actions for domains without a dedicated branch in available_actions."""
        power = "Turn off" if self.state == "on" else "Turn on"
        if self.domain in {"siren", "humidifier"}:
            return [power]
        if self.domain == "water_heater":
            # The state is the operation mode, such as eco, rather than on.
            return ["Turn on" if self.state == "off" else "Turn off"] if self._has_feature(8) else []
        if self.domain == "valve":
            actions = []
            if self._has_feature(1):
                actions.append("Open valve")
            if self._has_feature(2):
                actions.append("Close valve")
            if self._has_feature(8):
                actions.append("Stop valve")
            return actions
        if self.domain == "vacuum":
            actions = []
            if self._has_feature(8192):
                actions.append("Start cleaning")
            if self._has_feature(4):
                actions.append("Pause cleaning")
            if self._has_feature(8):
                actions.append("Stop cleaning")
            if self._has_feature(16):
                actions.append("Return to dock")
            if self._has_feature(512):
                actions.append("Locate")
            return actions
        if self.domain == "lawn_mower":
            actions = []
            if self._has_feature(1):
                actions.append("Start mowing")
            if self._has_feature(2):
                actions.append("Pause mowing")
            if self._has_feature(4):
                actions.append("Return to dock")
            return actions
        if self.domain == "alarm_control_panel":
            disarm = self.state.startswith("armed") or self.state in {"triggered", "pending", "arming"}
            if self._alarm_needs_code():
                return []  # Code-entry controls are listed as adjustable controls.
            if disarm:
                return ["Disarm"]
            return [action for action, flag in self._ALARM_ARMING if self._has_feature(flag)]
        return None

    def supports_media_feature(self, flag: int) -> bool:
        return self.domain == "media_player" and self.supports_feature(flag)

    def supports_feature(self, flag: int) -> bool:
        features = self.attributes.get("supported_features")
        if isinstance(features, int):
            return bool(features & flag)
        return True

    def control_for_action(self, action: str) -> AdjustableControl | None:
        return next(
            (control for control in self.adjustable_controls() if control.action == action),
            None,
        )

    def set_adjustable_value(self, action: str, value: float | str) -> None:
        if action in {"Set brightness", "Adjust brightness"}:
            self.set_brightness_percentage(round(float(value)))
        elif action == "Set temperature":
            self.attributes["temperature"] = float(value)
        elif action == "Set low temperature":
            self.attributes["target_temp_low"] = float(value)
        elif action == "Set high temperature":
            self.attributes["target_temp_high"] = float(value)
        elif action == "Set HVAC mode":
            self.state = str(value)
        elif action == "Set preset":
            self.attributes["preset_mode"] = str(value)
        elif action == "Set fan mode":
            self.attributes["fan_mode"] = str(value)
        elif action == "Set volume":
            self.attributes["volume_level"] = max(0, min(100, float(value))) / 100
        elif action == "Select input":
            self.attributes["source"] = str(value)
        elif action == "Set sound mode":
            self.attributes["sound_mode"] = str(value)
        elif action == "Set repeat":
            self.attributes["repeat"] = str(value)
        elif action == "Set speed":
            percentage = max(0, min(100, round(float(value))))
            self.attributes["percentage"] = percentage
            self.state = "off" if percentage == 0 else "on"
        elif action == "Set position":
            self.attributes["current_position"] = max(0, min(100, round(float(value))))
        elif action == "Set value":
            self.state = _format_number(float(value))
        elif action == "Choose option":
            self.state = str(value)
        elif action == "Set text":
            self.state = str(value)
        else:
            raise ValueError(f"Action has no adjustable value: {action}")

    def state_summary(self) -> str:
        state = self.state.replace("_", " ")
        if self.state in {"unavailable", "unknown"}:
            return state
        if self.domain == "light" and self.state == "on":
            percentage = self.brightness_percentage()
            if percentage is not None:
                return f"on, brightness {percentage} percent"
        if self.domain == "climate":
            return self._climate_summary(state)
        if self.domain == "media_player":
            details: list[str] = []
            title = self.attributes.get("media_title")
            artist = self.attributes.get("media_artist")
            album = self.attributes.get("media_album_name")
            if title:
                media = str(title)
                if artist:
                    media += f" by {artist}"
                if album:
                    media += f", from {album}"
                details.append(media)
            volume = self.attributes.get("volume_level")
            if isinstance(volume, (int, float)):
                details.append(f"volume {round(volume * 100)} percent")
            source = self.attributes.get("source")
            if source:
                details.append(f"input {source}")
            return ", ".join([state, *details])
        if self.domain == "fan" and isinstance(self.attributes.get("percentage"), (int, float)):
            return f"{state}, speed {round(float(self.attributes['percentage']))} percent"
        if self.domain == "cover" and isinstance(self.attributes.get("current_position"), (int, float)):
            return f"{state}, open {round(float(self.attributes['current_position']))} percent"
        if self.domain == "binary_sensor":
            wording = _BINARY_SENSOR_WORDS.get(str(self.attributes.get("device_class") or ""))
            if wording is not None and self.state in {"on", "off"}:
                return wording[0] if self.state == "on" else wording[1]
        if self.domain == "sensor":
            unit = self.attributes.get("unit_of_measurement")
            return f"{state} {_spoken_unit(unit)}".strip() if unit else state
        if self.domain == "weather":
            state = _WEATHER_CONDITIONS.get(self.state, state.replace("-", " "))
            details: list[str] = []
            temperature = self.attributes.get("temperature")
            if isinstance(temperature, (int, float)):
                unit = _spoken_unit(self.attributes.get("temperature_unit") or "")
                temperature_text = _format_number(float(temperature))
                details.append(f"temperature {temperature_text} {unit}".strip())
            humidity = self.attributes.get("humidity")
            if isinstance(humidity, (int, float)):
                details.append(f"humidity {_format_number(float(humidity))} percent")
            return ", ".join([state, *details])
        if self.domain == "automation":
            summary = "enabled" if self.state == "on" else "disabled"
            return _append_last_triggered(summary, self.attributes.get("last_triggered"))
        if self.domain == "script":
            return _append_last_triggered(state, self.attributes.get("last_triggered"))
        if self.domain == "update":
            if self.state != "on":
                return "up to date"
            installed = self.attributes.get("installed_version")
            latest = self.attributes.get("latest_version")
            if installed and latest:
                return f"update available, installed {installed}, latest {latest}"
            return "update available"
        return state

    def _climate_summary(self, state: str) -> str:
        target = self.attributes.get("temperature")
        low = self.attributes.get("target_temp_low")
        high = self.attributes.get("target_temp_high")
        unit = self.attributes.get("temperature_unit") or "degrees"
        current = self.attributes.get("current_temperature")
        action = self.attributes.get("hvac_action")
        prefix = state
        if isinstance(action, str) and action and action not in {"off", state}:
            prefix = f"{state}, {action}"
        if isinstance(target, (int, float)):
            summary = f"{prefix}, target {_format_number(float(target))} {unit}"
        elif isinstance(low, (int, float)) and isinstance(high, (int, float)):
            summary = (
                f"{prefix}, target {_format_number(float(low))} to "
                f"{_format_number(float(high))} {unit}"
            )
        else:
            summary = prefix
        if isinstance(current, (int, float)):
            summary += f", current {_format_number(float(current))} {unit}"
        return summary

    def spoken_label(self) -> str:
        return f"{self.name}, {self.state_summary()}"

    def searchable_text(self) -> str:
        return " ".join(
            (self.entity_id, self.name, self.area, self.domain, self.state_summary())
        ).lower()

    def details_text(self) -> str:
        lines = [
            f"Name: {self.name}",
            f"State: {self.state_summary()}",
            f"Area: {self.area}",
            f"Entity ID: {self.entity_id}",
        ]
        if self.attributes:
            lines.extend(
                (
                    "",
                    "Attributes and configuration:",
                    json.dumps(self.attributes, indent=2, sort_keys=True),
                )
            )
        return "\n".join(lines)

    def available_actions(self) -> list[str]:
        favorite_action = "Remove from favourites" if self.favorite else "Add to favourites"
        if self.state == "unavailable":
            return [favorite_action, "View details"]
        if self.domain == "cover":
            actions = []
            if self.supports_feature(1):
                actions.append("Open")
            if self.supports_feature(2):
                actions.append("Close")
            if self.supports_feature(8):
                actions.append("Stop cover")
            return [*actions, *(control.action for control in self.adjustable_controls()),
                    favorite_action, "View details"]
        if self.domain == "media_player":
            actions: list[str] = []
            if self.state == "off" and self.supports_media_feature(MEDIA_FEATURE_TURN_ON):
                actions.append("Turn on")
            elif self.state != "off" and self.supports_media_feature(MEDIA_FEATURE_TURN_OFF):
                actions.append("Turn off")
            if self.state == "playing" and self.supports_media_feature(MEDIA_FEATURE_PAUSE):
                actions.append("Pause")
            elif self.supports_media_feature(MEDIA_FEATURE_PLAY):
                actions.append("Play")
            if self.supports_media_feature(MEDIA_FEATURE_STOP):
                actions.append("Stop")
            if self.supports_media_feature(MEDIA_FEATURE_PREVIOUS_TRACK):
                actions.append("Previous track")
            if self.supports_media_feature(MEDIA_FEATURE_NEXT_TRACK):
                actions.append("Next track")
            if self.supports_media_feature(MEDIA_FEATURE_VOLUME_MUTE):
                muted = bool(self.attributes.get("is_volume_muted"))
                actions.append("Unmute" if muted else "Mute")
            if self.supports_media_feature(MEDIA_FEATURE_SHUFFLE_SET):
                shuffling = bool(self.attributes.get("shuffle"))
                actions.append("Turn shuffle off" if shuffling else "Turn shuffle on")
            return [
                *actions,
                *(control.action for control in self.adjustable_controls()),
                favorite_action,
                "View details",
            ]
        if self.domain == "light":
            actions = ["Turn off" if self.state == "on" else "Turn on"]
            return [*actions, *(control.action for control in self.adjustable_controls()), favorite_action, "View details"]
        if self.domain in {"switch", "fan", "input_boolean"}:
            extra = []
            if self.domain == "fan" and self._has_feature(2):
                extra.append("Stop oscillating" if self.attributes.get("oscillating") else "Start oscillating")
            return [
                "Turn off" if self.state == "on" else "Turn on",
                *extra,
                *(control.action for control in self.adjustable_controls()),
                favorite_action,
                "View details",
            ]
        if self.domain == "climate":
            power = []
            if self.state == "off" and self.supports_feature(CLIMATE_FEATURE_TURN_ON):
                power.append("Turn on")
            elif self.state != "off" and self.supports_feature(CLIMATE_FEATURE_TURN_OFF):
                power.append("Turn off")
            # Controls come first so Enter opens the temperature dialog rather
            # than switching a heating system off.
            return [*(c.action for c in self.adjustable_controls()), *power,
                    favorite_action, "View details"]
        if self.domain == "lock":
            actions = ["Unlock" if self.state == "locked" else "Lock"]
            if self._has_feature(1):
                actions.append("Open latch")
            return [*actions, favorite_action, "View details"]
        if self.domain in {"scene", "script"}:
            return ["Activate", favorite_action, "View details"]
        if self.domain == "automation":
            return ["Disable" if self.state == "on" else "Enable", "Run", favorite_action, "View details"]
        if self.domain == "update":
            actions = ["Install update"] if self.state == "on" and self.supports_feature(1) else []
            return [*actions, favorite_action, "View details"]
        if self.domain == "calendar":
            return ["View upcoming events", favorite_action, "View details"]
        if self.domain in {"button", "input_button"}:
            return ["Press", favorite_action, "View details"]
        more = self._additional_actions()
        if more is not None:
            return [*more, *(control.action for control in self.adjustable_controls()),
                    favorite_action, "View details"]
        return [*(control.action for control in self.adjustable_controls()), favorite_action, "View details"]

    def needs_confirmation(self, action: str) -> bool:
        """Actions that open the home to the outside, or can't be undone remotely.

        Enter and Space run the primary action immediately, so a stray key press
        must not be able to unlock a door or raise a garage door.
        """
        if action in {"Unlock", "Open latch"}:
            return True
        if action == "Open" and self.domain == "cover":
            return self.attributes.get("device_class") in {"garage", "gate", "door"}
        return False

    def primary_action(self) -> str:
        ignored = {"Add to favourites", "Remove from favourites", "View details"}
        return next(
            (action for action in self.available_actions() if action not in ignored),
            "View details",
        )

    def secondary_control(self) -> AdjustableControl | None:
        return next(iter(self.adjustable_controls()), None)


@dataclass(frozen=True, slots=True)
class ActivityEntry:
    when: str
    name: str
    message: str
    entity_id: str = ""
    domain: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    def spoken_label(self) -> str:
        return f"{self.name}: {self.message}, {relative_time(self.when)}"

    def details_text(self) -> str:
        lines = [
            f"When: {self.when}",
            f"Name: {self.name}",
            f"Activity: {self.message}",
        ]
        if self.entity_id:
            lines.append(f"Entity ID: {self.entity_id}")
        if self.domain:
            lines.append(f"Domain: {self.domain}")
        if self.raw:
            lines.extend(("", "Full logbook data:", json.dumps(self.raw, indent=2, sort_keys=True)))
        return "\n".join(lines)


class EntityCollection:
    def __init__(self, entities: Iterable[Entity]) -> None:
        self._entities = list(entities)
        self._positions = {entity.entity_id: index for index, entity in enumerate(self._entities)}

    def get(self, entity_id: str) -> Entity | None:
        position = self._positions.get(entity_id)
        return self._entities[position] if position is not None else None

    def upsert(self, entity: Entity) -> bool:
        """Add or replace one entity; True if it is new."""
        position = self._positions.get(entity.entity_id)
        if position is None:
            self._positions[entity.entity_id] = len(self._entities)
            self._entities.append(entity)
            return True
        self._entities[position] = entity
        return False

    def remove(self, entity_id: str) -> bool:
        position = self._positions.pop(entity_id, None)
        if position is None:
            return False
        del self._entities[position]
        self._positions = {e.entity_id: index for index, e in enumerate(self._entities)}
        return True

    def all(self) -> list[Entity]:
        return _sort_entities(self._entities)

    def favorites(self) -> list[Entity]:
        return _sort_entities(entity for entity in self._entities if entity.favorite)

    def in_domains(self, *domains: str) -> list[Entity]:
        return _sort_entities(entity for entity in self._entities if entity.domain in domains)

    def grouped_by_area(self) -> list[Entity]:
        return sorted(
            self._entities,
            key=lambda item: (item.area.casefold(), item.name.casefold(), item.entity_id),
        )

    def domains(self) -> list[str]:
        return sorted({entity.domain for entity in self._entities})

    def search(self, query: str) -> list[Entity]:
        terms = query.lower().split()
        if not terms:
            return self.all()
        return _sort_entities(
            entity
            for entity in self._entities
            if all(term in entity.searchable_text() for term in terms)
        )


def domain_view_label(domain: str) -> str:
    irregular = {
        "binary_sensor": "Binary sensors",
        "climate": "Climate",
        "notify": "Notifications",
        "tts": "Text to speech",
        "stt": "Speech to text",
        "todo": "To-do lists",
        "sun": "Sun",
        "event": "Events",
        "media_player": "Media players",
        "person": "People",
        "weather": "Weather",
    }
    if domain in irregular:
        return irregular[domain]
    words = domain.replace("_", " ").capitalize()
    if words.endswith(("s", "x", "z", "ch", "sh")):
        return f"{words}es"
    if words.endswith("y") and words[-2:-1] not in "aeiou":
        return f"{words[:-1]}ies"
    return f"{words}s"


def sort_activity(entries: Iterable[ActivityEntry]) -> list[ActivityEntry]:
    return sorted(entries, key=lambda entry: _activity_time(entry.when), reverse=True)


def _sort_entities(entities: Iterable[Entity]) -> list[Entity]:
    return sorted(entities, key=lambda item: (item.name.casefold(), item.entity_id))


def _activity_time(value: str) -> datetime:
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc)


# (state "on", state "off") as people say it, keyed by binary_sensor device_class.
_BINARY_SENSOR_WORDS = {
    "battery": ("low", "normal"),
    "battery_charging": ("charging", "not charging"),
    "carbon_monoxide": ("carbon monoxide detected", "clear"),
    "cold": ("cold", "normal"),
    "connectivity": ("connected", "disconnected"),
    "door": ("open", "closed"),
    "garage_door": ("open", "closed"),
    "gas": ("gas detected", "clear"),
    "heat": ("hot", "normal"),
    "light": ("light detected", "no light"),
    "lock": ("unlocked", "locked"),
    "moisture": ("wet", "dry"),
    "motion": ("motion detected", "clear"),
    "moving": ("moving", "not moving"),
    "occupancy": ("occupied", "clear"),
    "opening": ("open", "closed"),
    "plug": ("plugged in", "unplugged"),
    "power": ("power detected", "no power"),
    "presence": ("home", "away"),
    "problem": ("problem", "OK"),
    "running": ("running", "not running"),
    "safety": ("unsafe", "safe"),
    "smoke": ("smoke detected", "clear"),
    "sound": ("sound detected", "clear"),
    "tamper": ("tampering detected", "clear"),
    "update": ("update available", "up to date"),
    "vibration": ("vibration detected", "clear"),
    "window": ("open", "closed"),
}

_WEATHER_CONDITIONS = {
    "partlycloudy": "partly cloudy",
    "clear-night": "clear night",
    "lightning-rainy": "thunderstorms with rain",
    "snowy-rainy": "sleet",
    "windy-variant": "windy and cloudy",
    "exceptional": "exceptional weather",
}


def _format_number(value: float) -> str:
    return str(int(value)) if value.is_integer() else str(value)


def _spoken_unit(value: object) -> str:
    text = str(value)
    return {
        "\N{DEGREE SIGN}C": "degrees Celsius",
        "\N{DEGREE SIGN}F": "degrees Fahrenheit",
    }.get(text, text)


def relative_time(value: str, now: datetime | None = None) -> str:
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    seconds = max(0, int((current.astimezone(timezone.utc) - when.astimezone(timezone.utc)).total_seconds()))
    if seconds < 60:
        return "just now" if seconds < 10 else f"{seconds} seconds ago"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = hours // 24
    return f"{days} day{'s' if days != 1 else ''} ago"


def _append_last_triggered(summary: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        return summary
    return f"{summary}, last triggered {_last_triggered_time(value)}"


def _last_triggered_time(value: str, now: datetime | None = None) -> str:
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    age = current.astimezone(timezone.utc) - when.astimezone(timezone.utc)
    if age < timedelta(days=2):
        return relative_time(value, current)
    local = when.astimezone()
    return f"{local.day} {local:%b %Y %H:%M}"


def history_lines(rows: list[dict[str, Any]], limit: int = 500) -> list[str]:
    """Plain-text state history, newest first: 'Sat 09:15, on' for each change."""
    lines: list[str] = []
    for row in rows:
        state = str(row.get("state", ""))
        stamp = row.get("last_changed") or row.get("last_updated")
        if not isinstance(stamp, str):
            continue
        try:
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        lines.append((when, f"{when.astimezone():%a %d %b %H:%M:%S}, {state.replace('_', ' ')}"))
    lines.sort(key=lambda pair: pair[0], reverse=True)
    return [text for _when, text in lines[:limit]]

def calendar_event_lines(events: list[dict[str, Any]]) -> list[str]:
    """One spoken line per event: 'Sat 12 Dec, all day: Bin day' or 'Mon 14 Dec 09:00 to 10:00: Dentist, at Main St'."""
    parsed: list[tuple[datetime, str]] = []
    for event in events:
        start, end = event.get("start"), event.get("end")
        if isinstance(start, dict):
            start = start.get("dateTime") or start.get("date")
        if isinstance(end, dict):
            end = end.get("dateTime") or end.get("date")
        if not isinstance(start, str):
            continue
        try:
            when = datetime.fromisoformat(start.replace("Z", "+00:00"))
        except ValueError:
            continue
        summary = str(event.get("summary") or "Untitled event")
        if "T" in start:
            local = when.astimezone() if when.tzinfo else when
            text = f"{local:%a %d %b %H:%M}"
            if isinstance(end, str) and "T" in end:
                try:
                    finish = datetime.fromisoformat(end.replace("Z", "+00:00"))
                    finish = finish.astimezone() if finish.tzinfo else finish
                    same_day = finish.date() == local.date()
                    text += f" to {finish:%H:%M}" if same_day else f" to {finish:%a %d %b %H:%M}"
                except ValueError:
                    pass
        else:
            text = f"{when:%a %d %b}"
            try:
                # An all-day event ends on the day after its last one.
                last = datetime.fromisoformat(str(end)) - timedelta(days=1)
                if last > when:
                    text += f" to {last:%a %d %b}"
            except (TypeError, ValueError):
                pass
            text += ", all day"
        line = f"{text}: {summary}"
        if event.get("location"):
            line += f", at {event['location']}"
        # Treat all-day dates and times without an offset as local time.
        parsed.append((when.astimezone(timezone.utc), line))
    return [line for _when, line in sorted(parsed, key=lambda pair: pair[0])]
