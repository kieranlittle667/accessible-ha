"""Accessible administration records and offline operations."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
from typing import Any

from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.homeassistant.websocket_commands import (
    get_lovelace_configuration,
    list_lovelace_dashboards,
    save_lovelace_configuration,
)
from accessible_ha.models import Entity


ADMIN_SECTIONS = ("Dashboards", "Automations", "Scripts", "Integrations", "Add-ons")
LIVE_ADMIN_SECTIONS = (
    "Dashboards",
    "Automations",
    "Scripts",
    "System information",
    "Logs",
)


@dataclass(slots=True)
class AdministrationItem:
    item_id: str
    section: str
    name: str
    summary: str
    configuration: dict[str, Any]
    details: str | None = None

    def spoken_label(self) -> str:
        return f"{self.name}, {self.summary}"

    def configuration_text(self) -> str:
        if self.details is not None:
            return self.details
        return json.dumps(self.configuration, indent=2, sort_keys=True)


class DemoAdministrationController:
    """Offline administration controller shaped for a future HA-backed adapter."""

    def __init__(self) -> None:
        self._items = [
            AdministrationItem(
                "dashboard-home",
                "Dashboards",
                "Home",
                "2 views",
                {"title": "Home", "views": ["Overview", "Security"]},
            ),
            AdministrationItem(
                "automation-hall-light",
                "Automations",
                "Hall motion lighting",
                "enabled",
                {
                    "trigger": [{"platform": "state", "entity_id": "binary_sensor.hall_motion", "to": "on"}],
                    "action": [{"service": "light.turn_on", "target": {"entity_id": "light.hall"}}],
                },
            ),
            AdministrationItem(
                "script-leave-home",
                "Scripts",
                "Leave home",
                "ready to run",
                {
                    "sequence": [
                        {"service": "light.turn_off", "target": {"area_id": "downstairs"}},
                        {"service": "lock.lock", "target": {"entity_id": "lock.front_door"}},
                    ]
                },
            ),
            AdministrationItem(
                "integration-hue",
                "Integrations",
                "Philips Hue",
                "loaded, 8 devices",
                {"domain": "hue", "entry_state": "loaded"},
            ),
            AdministrationItem(
                "addon-studio-code",
                "Add-ons",
                "Studio Code Server",
                "update available",
                {"installed_version": "5.17.0", "available_version": "5.18.0"},
            ),
        ]

    def items(self, section: str) -> list[AdministrationItem]:
        return [item for item in self._items if item.section == section]

    def create(self, section: str, name: str, configuration: dict[str, Any]) -> str:
        number = len(self.items(section)) + 1
        item = AdministrationItem(
            f"{section.lower().replace(' ', '-')}-{number}",
            section,
            name,
            self._summary_for(section, configuration),
            deepcopy(configuration),
        )
        self._items.append(item)
        return f"{section[:-1] if section.endswith('s') else section} created. {item.name}."

    def update(self, item: AdministrationItem, name: str, configuration: dict[str, Any]) -> str:
        item.name = name
        item.configuration = deepcopy(configuration)
        item.summary = self._summary_for(item.section, configuration)
        return f"{item.section[:-1] if item.section.endswith('s') else item.section} saved. {item.name}."

    def delete(self, item: AdministrationItem) -> str:
        self._items.remove(item)
        return f"{item.section[:-1] if item.section.endswith('s') else item.section} deleted. {item.name}."

    def perform(self, item: AdministrationItem) -> str:
        if item.section == "Automations":
            return f"Automation triggered. {item.name}."
        if item.section == "Scripts":
            return f"Script run. {item.name}."
        if item.section == "Integrations":
            return f"Integration reconfiguration is ready for a live Home Assistant connection. {item.name}."
        if item.section == "Add-ons":
            item.configuration["installed_version"] = item.configuration.get("available_version")
            item.summary = "up to date"
            return f"Add-on updated. {item.name} is up to date."
        return f"Dashboard opened for editing. {item.name}."

    def _summary_for(self, section: str, configuration: dict[str, Any]) -> str:
        if section == "Dashboards":
            return f"{len(configuration.get('views', []))} views"
        if section == "Automations":
            return "enabled"
        if section == "Scripts":
            return "ready to run"
        if section == "Integrations":
            return str(configuration.get("entry_state", "configured"))
        if section == "Add-ons":
            return "update available"
        return "configured"


class LiveAdministrationController:
    """Read and edit supported configuration on a connected Home Assistant."""

    SECTION_DOMAINS = {
        "Automations": "automation",
        "Scripts": "script",
    }

    def __init__(self, controller: LiveEntityController) -> None:
        self.controller = controller

    def items(self, section: str) -> list[AdministrationItem]:
        if section == "Dashboards":
            dashboards = self.controller.client.websocket_command(
                list_lovelace_dashboards(1)
            )
            if not isinstance(dashboards, list):
                raise HomeAssistantRequestError(
                    "Home Assistant returned an invalid dashboard list."
                )
            return sorted(
                (self._dashboard_item(item) for item in dashboards if isinstance(item, dict)),
                key=lambda item: item.name.casefold(),
            )
        if section == "System information":
            return [
                AdministrationItem(
                    "system-information",
                    section,
                    "Home Assistant",
                    "current settings and version",
                    self.controller.client.system_information(),
                )
            ]
        if section == "Logs":
            entries = self.controller.client.system_log()
            log = "\n\n".join(_log_entry_text(entry) for entry in entries)
            return [
                AdministrationItem(
                    "logs",
                    section,
                    "Warnings and errors",
                    f"{len(entries)} entries",
                    {},
                    log or "No warnings or errors reported.",
                )
            ]
        domain = self.SECTION_DOMAINS[section]
        return [self._item_for(entity, section) for entity in self.controller.cached_entities().in_domains(domain)]

    def refresh(self) -> None:
        self.controller.refresh()

    def can_edit(self, item: AdministrationItem) -> bool:
        return item.section == "Dashboards" or self._configuration_id(item) is not None

    def configuration(self, item: AdministrationItem) -> dict[str, object]:
        if item.section == "Dashboards":
            result = self.controller.client.websocket_command(
                get_lovelace_configuration(1, self._dashboard_url_path(item))
            )
            if not isinstance(result, dict):
                raise HomeAssistantRequestError(
                    "Home Assistant returned invalid dashboard configuration."
                )
            return result
        config_id = self._configuration_id(item)
        if config_id is None:
            raise ValueError(
                f"{item.name} does not expose an editable Home Assistant UI configuration ID."
            )
        return self.controller.client.ui_configuration(
            "automation" if item.section == "Automations" else "script",
            config_id,
        )

    def save_configuration(
        self, item: AdministrationItem, configuration: dict[str, object]
    ) -> str:
        if item.section == "Dashboards":
            self.controller.client.websocket_command(
                save_lovelace_configuration(
                    1, self._dashboard_url_path(item), configuration
                )
            )
            return f"Dashboard configuration saved. {item.name}."
        config_id = self._configuration_id(item)
        if config_id is None:
            raise ValueError(
                f"{item.name} does not expose an editable Home Assistant UI configuration ID."
            )
        self.controller.client.save_ui_configuration(
            "automation" if item.section == "Automations" else "script",
            config_id,
            configuration,
        )
        self.controller.refresh()
        singular = "Automation" if item.section == "Automations" else "Script"
        return f"{singular} configuration saved. {item.name}."

    def _find_entity(self, entity_id: str) -> Entity:
        return next(
            entity
            for entity in self.controller.cached_entities().all()
            if entity.entity_id == entity_id
        )

    def _item_for(self, entity: Entity, section: str) -> AdministrationItem:
        return AdministrationItem(
            entity.entity_id,
            section,
            entity.name,
            entity.state_summary(),
            {
                "entity_id": entity.entity_id,
                "state": entity.state,
                "attributes": entity.attributes,
            },
        )

    @staticmethod
    def _dashboard_item(configuration: dict[str, Any]) -> AdministrationItem:
        url_path = configuration.get("url_path")
        path = str(url_path) if url_path else None
        name = str(configuration.get("title") or path or "Overview")
        location = path or "default dashboard"
        return AdministrationItem(
            path or "default-dashboard",
            "Dashboards",
            name,
            location,
            dict(configuration),
        )

    @staticmethod
    def _dashboard_url_path(item: AdministrationItem) -> str | None:
        url_path = item.configuration.get("url_path")
        return str(url_path) if url_path else None

    def _configuration_id(self, item: AdministrationItem) -> str | None:
        entity = self._find_entity(item.item_id)
        if item.section == "Scripts":
            return entity.entity_id.partition(".")[2]
        config_id = entity.attributes.get("id")
        return str(config_id) if config_id else None


def _log_entry_text(entry: dict[str, object]) -> str:
    level = str(entry.get("level", "Log"))
    source = str(entry.get("name", "Home Assistant"))
    messages = entry.get("message", [])
    if isinstance(messages, list):
        message = "\n".join(str(value) for value in messages)
    else:
        message = str(messages)
    count = entry.get("count")
    repeated = f" (occurred {count} times)" if isinstance(count, int) and count > 1 else ""
    return f"{level}: {source}{repeated}\n{message}".strip()
