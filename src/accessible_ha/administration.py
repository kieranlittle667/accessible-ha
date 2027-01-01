"""Administration items, and the demo and live controllers behind them."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import re
import time
from typing import Any

from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.homeassistant.websocket_commands import (
    get_lovelace_configuration,
    get_trace,
    list_traces,

    get_persistent_notifications,
    list_lovelace_dashboards,
    save_lovelace_configuration,
    validate_automation_parts,
    validate_config_parts,
)
from accessible_ha.maintenance import (
    DEFAULT_BATTERY_LEVEL, integration_names, integration_problems, load_repairs, low_batteries, repair_link,
    set_repair_ignored, unavailable_entities,
)
from accessible_ha.models import Entity


ADMIN_SECTIONS = ("Dashboards", "Automations", "Scripts", "Integrations", "Add-ons")
LIVE_ADMIN_SECTIONS = (
    "Dashboards",
    "Automations",
    "Scripts",
    "Notifications",
    "Repairs",
    "Integrations with problems",
    "Low batteries",
    "Maintenance",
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
    """Sample administration items for demo mode."""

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

    def __init__(self, controller: LiveEntityController, battery_level: int = DEFAULT_BATTERY_LEVEL) -> None:
        self.controller = controller
        self.battery_level = battery_level

    def items(self, section: str) -> list[AdministrationItem]:
        if section == "Dashboards":
            dashboards = self.controller.client.websocket_command(
                list_lovelace_dashboards(1)
            )
            if not isinstance(dashboards, list):
                raise HomeAssistantRequestError(
                    "Home Assistant returned an invalid dashboard list."
                )
            # Older HA releases omit the implicit Overview from this list;
            # newer releases can expose it explicitly at "lovelace".
            dashboards = [item for item in dashboards if isinstance(item, dict)]
            if not any(item.get("url_path") in {None, "", "lovelace"} for item in dashboards):
                dashboards.append({"title": "Overview", "url_path": None})
            return sorted(
                (self._dashboard_item(item) for item in dashboards if isinstance(item, dict)),
                key=lambda item: item.name.casefold(),
            )
        if section == "Notifications":
            return self._notification_items()
        if section == "Repairs":
            return self._repair_items()
        if section == "Integrations with problems":
            return self._integration_items()
        if section == "Low batteries":
            return self._battery_items()
        if section == "Maintenance":
            return self._maintenance_items()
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
            items = [
                AdministrationItem(
                    "logs",
                    section,
                    "Warnings and errors",
                    f"{len(entries)} entries",
                    {"entries": len(entries)},
                    log or "No warnings or errors reported.",
                )
            ]
            try:
                full = self.controller.client.error_log()
                summary = "latest 1000 lines"
                text = full or "The log is empty."
            except HomeAssistantRequestError as error:
                summary, text = "unavailable", str(error)
            items.append(AdministrationItem("full-log", section, "Full log", summary, {}, text))
            return items
        domain = self.SECTION_DOMAINS[section]
        return [self._item_for(entity, section) for entity in self.controller.cached_entities().in_domains(domain)]

    def refresh(self) -> None:
        self.controller.refresh()

    def _notification_items(self) -> list[AdministrationItem]:
        data = self.controller.client.websocket_command(get_persistent_notifications(1))
        # Current Home Assistant returns a list; older versions a dict keyed by id.
        if isinstance(data, dict):
            rows = list(data.items())
        elif isinstance(data, list):
            rows = [(str(index), row) for index, row in enumerate(data)]
        else:
            raise HomeAssistantRequestError("Home Assistant returned invalid notifications.")
        items = []
        for key, row in rows:
            if not isinstance(row, dict):
                continue
            title = str(row.get("title") or "Notification")
            message = str(row.get("message") or "")
            created = str(row.get("created_at") or "")
            items.append(AdministrationItem(
                str(row.get("notification_id") or key), "Notifications", title,
                created or "no date", dict(row), f"{title}\n{created}\n\n{message}".strip(),
            ))
        return sorted(items, key=lambda item: str(item.configuration.get("created_at", "")), reverse=True)

    def can_dismiss(self, item: AdministrationItem) -> bool:
        return item.section == "Notifications" or self.is_warnings(item)

    def is_warnings(self, item: AdministrationItem) -> bool:
        """The list of warnings, which Home Assistant can only clear as a whole."""
        return item.section == "Logs" and bool(item.configuration.get("entries"))

    def dismiss(self, item: AdministrationItem) -> str:
        if not self.can_dismiss(item):
            raise ValueError(f"{item.name} is not a notification.")
        if self.is_warnings(item):
            self.controller.client.call_developer_action("system_log", "clear")
            return "Warnings and errors cleared."
        self.controller.client.call_developer_action(
            "persistent_notification", "dismiss", {"notification_id": item.item_id})
        return f"Notification dismissed. {item.name}."

    def _repair_items(self) -> list[AdministrationItem]:
        return [
            AdministrationItem(repair.item_id, "Repairs", repair.title, repair.summary, repair.issue, repair.details)
            for repair in load_repairs(self.controller.client)
        ]

    def can_ignore(self, item: AdministrationItem) -> bool:
        return item.section == "Repairs" and all(
            isinstance(item.configuration.get(key), str) for key in ("domain", "issue_id"))

    def can_fix(self, item: AdministrationItem) -> bool:
        return self.can_ignore(item) and item.configuration.get("is_fixable") is True

    def has_link(self, item: AdministrationItem) -> bool:
        return item.section == "Repairs" and bool(
            repair_link(item.configuration, self.controller.client.connection.base_url))

    def is_ignored(self, item: AdministrationItem) -> bool:
        return item.section == "Repairs" and bool(item.configuration.get("ignored"))

    def toggle_ignored(self, item: AdministrationItem) -> str:
        if not self.can_ignore(item):
            raise ValueError(f"{item.name} can't be ignored.")
        ignore = not self.is_ignored(item)
        set_repair_ignored(self.controller.client, item.configuration, ignore)
        return f"Repair {'ignored' if ignore else 'no longer ignored'}. {item.name}."

    def _integration_items(self) -> list[AdministrationItem]:
        return [
            AdministrationItem(problem.entry_id, "Integrations with problems", problem.name, problem.summary,
                               {"can_reload": problem.can_reload}, problem.details())
            for problem in integration_problems(self.controller.client)
        ]

    def can_reload(self, item: AdministrationItem) -> bool:
        return item.section == "Integrations with problems" and item.configuration.get("can_reload") is True

    def reload(self, item: AdministrationItem) -> str:
        """Set an integration up again and say how it went."""
        if not self.can_reload(item):
            raise ValueError(f"{item.name} can't be reloaded.")
        client = self.controller.client
        if client.reload_integration(item.item_id):
            return f"Restart Home Assistant to finish reloading {item.name}."
        problem = next((found for found in integration_problems(client) if found.entry_id == item.item_id), None)
        if problem is None:
            return f"Integration reloaded. {item.name}."
        reason = f" {problem.reason}" if problem.reason else ""
        return f"{item.name} still isn't working.{reason}"

    def _battery_items(self) -> list[AdministrationItem]:
        batteries = low_batteries(self.controller.cached_entities().all(), self.battery_level)
        platforms = self.controller.client.entity_platforms
        names = integration_names(
            self.controller.client, (platforms.get(battery.entity.entity_id, "") for battery in batteries))
        return [
            AdministrationItem(battery.entity.entity_id, "Low batteries", battery.entity.name, battery.summary, {},
                               battery.details(names.get(platforms.get(battery.entity.entity_id, ""), "")))
            for battery in batteries
        ]

    def _maintenance_items(self) -> list[AdministrationItem]:
        groups = unavailable_entities(self.controller.client, self.controller.cached_entities().all())
        return [
            AdministrationItem(group.integration, "Maintenance", group.name, group.summary, {}, group.details())
            for group in groups
        ]

    def can_edit(self, item: AdministrationItem) -> bool:
        if item.section == "Dashboards":
            return item.configuration.get("mode") != "yaml"
        if item.section not in self.SECTION_DOMAINS:
            return False
        entity = self._find_entity(item.item_id)
        return entity is not None and (
            item.section == "Scripts" or bool(entity.attributes.get("id"))
        )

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
        if not self.can_edit(item):
            raise ValueError(f"{item.name} is read-only or is no longer available.")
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
        self._validate(item.section, configuration)
        self.controller.client.save_ui_configuration(
            "automation" if item.section == "Automations" else "script",
            config_id,
            configuration,
        )
        self.controller.refresh()
        singular = "Automation" if item.section == "Automations" else "Script"
        return f"{singular} configuration saved. {item.name}."

    def can_trace(self, item: AdministrationItem) -> bool:
        return item.section in self.SECTION_DOMAINS and self._find_entity(item.item_id) is not None

    def traces(self, item: AdministrationItem) -> list[dict[str, object]]:
        """Recent runs, newest first, as Home Assistant reports them."""
        domain, config_id = self._trace_target(item)
        runs = self.controller.client.websocket_command(list_traces(1, domain, config_id))
        if not isinstance(runs, list):
            raise HomeAssistantRequestError("Home Assistant returned an invalid trace list.")
        runs = [run for run in runs if isinstance(run, dict) and isinstance(run.get("run_id"), str)]
        return sorted(runs, key=lambda run: _trace_start(run), reverse=True)

    def trace_text(self, item: AdministrationItem, run_id: str) -> str:
        domain, config_id = self._trace_target(item)
        trace = self.controller.client.websocket_command(get_trace(1, domain, config_id, run_id))
        if not isinstance(trace, dict):
            raise HomeAssistantRequestError("Home Assistant returned an invalid trace.")
        return describe_trace(trace)

    def _trace_target(self, item: AdministrationItem) -> tuple[str, str]:
        config_id = self._configuration_id(item)
        if config_id is None:
            raise ValueError(f"{item.name} has no configuration ID, so Home Assistant keeps no traces for it.")
        return self.SECTION_DOMAINS[item.section], config_id

    def _validate(self, section: str, configuration: dict[str, object]) -> None:
        parts = {}
        if section == "Automations":
            for singular, plural in (("trigger", "triggers"), ("condition", "conditions"), ("action", "actions")):
                if plural in configuration or singular in configuration:
                    parts[plural] = configuration.get(plural, configuration.get(singular))
        elif "sequence" in configuration:
            parts["actions"] = configuration["sequence"]
        if not parts:
            return
        client = self.controller.client
        try:
            validation = client.websocket_command(validate_config_parts(1, **parts))
        except HomeAssistantRequestError as error:
            if not any(text in str(error) for text in ("not a valid option", "extra keys not allowed")):
                raise
            # Home Assistant older than 2024.10 only knows the singular names.
            parts = {name[:-1]: value for name, value in parts.items()}
            validation = client.websocket_command(validate_automation_parts(1, **parts))
        if not isinstance(validation, dict):
            raise HomeAssistantRequestError("Home Assistant returned invalid configuration validation.")
        for name in parts:
            result = validation.get(name)
            if not isinstance(result, dict) or result.get("valid") is not True:
                error = result.get("error") if isinstance(result, dict) else "No validation result"
                raise ValueError(f"Invalid {name}: {error}")

    def can_run(self, item: AdministrationItem) -> bool:
        return item.section in self.SECTION_DOMAINS and self._find_entity(item.item_id) is not None

    def run(self, item: AdministrationItem) -> str:
        entity = self._require_entity(item)
        if item.section == "Automations":
            self.controller.client.call_service("automation", "trigger", entity.entity_id)
            return f"Automation triggered. {item.name}."
        self.controller.client.call_service("script", "turn_on", entity.entity_id)
        return f"Script started. {item.name}."

    def can_toggle(self, item: AdministrationItem) -> bool:
        return item.section == "Automations" and self._find_entity(item.item_id) is not None

    def toggle(self, item: AdministrationItem) -> str:
        entity = self._require_entity(item)
        enable = entity.state != "on"
        self.controller.client.call_service(
            "automation", "turn_on" if enable else "turn_off", entity.entity_id)
        self.controller.refresh()
        return f"Automation {'enabled' if enable else 'disabled'}. {item.name}."

    def delete(self, item: AdministrationItem) -> str:
        if not self.can_edit(item):
            raise ValueError(f"{item.name} is read-only or is no longer available.")
        config_id = self._configuration_id(item)
        if config_id is None:
            raise ValueError(f"{item.name} does not expose a Home Assistant UI configuration ID.")
        kind = "automation" if item.section == "Automations" else "script"
        self.controller.client.delete_ui_configuration(kind, config_id)
        self.controller.refresh()
        return f"{kind.capitalize()} deleted. {item.name}."

    def create(self, section: str, name: str, configuration: dict[str, object]) -> str:
        if section not in self.SECTION_DOMAINS:
            raise ValueError(f"{section} cannot be created here.")
        name = name.strip()
        if not name:
            raise ValueError("A name is required.")
        body = dict(configuration)
        body["alias"] = name
        self._validate(section, body)
        if section == "Automations":
            kind, config_id = "automation", str(int(time.time() * 1000))
            for key, value in (("description", ""), ("triggers", []), ("conditions", []),
                               ("actions", []), ("mode", "single")):
                if not any(k in body for k in (key, key[:-1])):
                    body[key] = value
        else:
            kind = "script"
            config_id = re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")
            if not config_id:
                raise ValueError("The script name must contain letters or numbers.")
            if self._script_exists(config_id):
                raise ValueError(f"A script called {config_id} already exists; choose another name.")
            body.setdefault("sequence", [])
        self.controller.client.save_ui_configuration(kind, config_id, body)
        self.controller.refresh()
        return f"{kind.capitalize()} created. {name}."

    def _script_exists(self, config_id: str) -> bool:
        """Saving to an ID that is in use replaces that script, whatever its entity is called."""
        if self._find_entity(f"script.{config_id}") is not None:
            return True
        try:
            self.controller.client.ui_configuration("script", config_id)
        except HomeAssistantRequestError as error:
            if "HTTP error 404" in str(error):
                return False
            raise
        return True

    def _require_entity(self, item: AdministrationItem) -> Entity:
        entity = self._find_entity(item.item_id)
        if entity is None:
            raise ValueError(f"{item.name} is no longer available.")
        return entity

    def _find_entity(self, entity_id: str) -> Entity | None:
        return next(
            (entity
            for entity in self.controller.cached_entities().all()
            if entity.entity_id == entity_id),
            None,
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
        if configuration.get("mode") == "yaml":
            location += ", YAML (read-only)"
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
        if item.section not in self.SECTION_DOMAINS:
            return None
        entity = self._find_entity(item.item_id)
        if entity is None:
            return None
        if item.section == "Scripts":
            entry = self.controller.client.websocket_command({
                "id": 1, "type": "config/entity_registry/get", "entity_id": entity.entity_id,
            })
            if not isinstance(entry, dict) or not isinstance(entry.get("unique_id"), str):
                raise HomeAssistantRequestError("Home Assistant did not return the script configuration ID.")
            return entry["unique_id"] or None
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


def _trace_start(run: dict[str, object]) -> str:
    timestamp = run.get("timestamp")
    start = timestamp.get("start") if isinstance(timestamp, dict) else None
    return start if isinstance(start, str) else ""


def trace_label(run: dict[str, object]) -> str:
    """One line for a list of runs: when, outcome, and where it stopped."""
    state = str(run.get("script_execution") or run.get("state") or "unknown").replace("_", " ")
    label = f"{_trace_start(run) or 'unknown time'}, {state}"
    if run.get("error"):
        label += f", error: {run['error']}"
    elif run.get("last_step"):
        label += f", last step {run['last_step']}"
    return label


_EXECUTION_WORDS = {
    "finished": "ran to the end",
    "failed_conditions": "stopped because a condition was not met",
    "failed_single": "stopped because it was already running",
    "failed_max_runs": "stopped because too many runs were already active",
    "failed_disabled": "did not run because it was disabled",
    "aborted": "was aborted",
    "cancelled": "was cancelled",
    "error": "stopped with an error",
}


def describe_trace(trace: dict[str, object]) -> str:
    """Turn a trace/get payload into plain text a screen reader can walk through."""
    timestamp = trace.get("timestamp") if isinstance(trace.get("timestamp"), dict) else {}
    execution = str(trace.get("script_execution") or "")
    lines = [
        f"Started: {timestamp.get('start', 'unknown')}",
        f"Finished: {timestamp.get('finish') or 'not finished'}",
        f"Outcome: {_EXECUTION_WORDS.get(execution, execution.replace('_', ' ') or 'unknown')}",
    ]
    if trace.get("error"):
        lines.append(f"Error: {trace['error']}")
    context = trace.get("trigger")
    if context:
        lines.append(f"Trigger: {context}")
    steps = trace.get("trace")
    rows: list[tuple[str, str, str]] = []
    if isinstance(steps, dict):
        for path, entries in steps.items():
            for entry in entries if isinstance(entries, list) else []:
                if not isinstance(entry, dict):
                    continue
                result = entry.get("result")
                if entry.get("error"):
                    outcome = f"error: {entry['error']}"
                elif isinstance(result, dict) and result.get("result") is False:
                    outcome = "condition not met"
                elif isinstance(result, dict) and result.get("result") is True:
                    outcome = "condition met"
                else:
                    outcome = "ran"
                rows.append((str(entry.get("timestamp", "")), str(path), outcome))
    if rows:
        lines.extend(("", "Steps in order:"))
        lines.extend(f"{path}: {outcome}" for _when, path, outcome in sorted(rows))
    return "\n".join(lines)
