"""Messages for documented Home Assistant WebSocket API capabilities."""

from __future__ import annotations

from typing import Any


def get_services(message_id: int) -> dict[str, Any]:
    return {"id": message_id, "type": "get_services"}


def call_service(
    message_id: int, domain: str, service: str, data: dict[str, object], *, return_response: bool = False
) -> dict[str, Any]:
    command: dict[str, Any] = {
        "id": message_id, "type": "call_service", "domain": domain, "service": service, "service_data": data,
    }
    if return_response:
        command["return_response"] = True
    return command


def execute_script(message_id: int, sequence: list[dict[str, object]]) -> dict[str, Any]:
    """Run steps as a script would, rendering any templates. Needs an administrator account."""
    return {"id": message_id, "type": "execute_script", "sequence": sequence}


def get_system_log(message_id: int) -> dict[str, Any]:
    return {"id": message_id, "type": "system_log/list"}


def list_lovelace_dashboards(message_id: int) -> dict[str, Any]:
    return {"id": message_id, "type": "lovelace/dashboards/list"}


def get_lovelace_configuration(
    message_id: int, url_path: str | None
) -> dict[str, Any]:
    command: dict[str, Any] = {"id": message_id, "type": "lovelace/config"}
    if url_path is not None:
        command["url_path"] = url_path
    return command


def save_lovelace_configuration(
    message_id: int, url_path: str | None, configuration: dict[str, object]
) -> dict[str, Any]:
    command: dict[str, Any] = {
        "id": message_id,
        "type": "lovelace/config/save",
        "config": configuration,
    }
    if url_path is not None:
        command["url_path"] = url_path
    return command


def validate_automation_parts(
    message_id: int,
    *,
    trigger: object | None = None,
    condition: object | None = None,
    action: object | None = None,
) -> dict[str, Any]:
    command: dict[str, Any] = {"id": message_id, "type": "validate_config"}
    for name, value in (("trigger", trigger), ("condition", condition), ("action", action)):
        if value is not None:
            command[name] = value
    return command


def validate_config_parts(message_id: int, **parts: object) -> dict[str, Any]:
    """validate_config with the plural names current Home Assistant expects
    (triggers, conditions, actions). Older versions used the singular names."""
    command: dict[str, Any] = {"id": message_id, "type": "validate_config"}
    command.update({name: value for name, value in parts.items() if value is not None})
    return command


def list_traces(message_id: int, domain: str, item_id: str) -> dict[str, Any]:
    """Recent runs of an automation or script (domain is automation or script)."""
    return {"id": message_id, "type": "trace/list", "domain": domain, "item_id": item_id}


def get_trace(message_id: int, domain: str, item_id: str, run_id: str) -> dict[str, Any]:
    return {
        "id": message_id, "type": "trace/get",
        "domain": domain, "item_id": item_id, "run_id": run_id,
    }


def get_persistent_notifications(message_id: int) -> dict[str, Any]:
    return {"id": message_id, "type": "persistent_notification/get"}


def list_repairs(message_id: int) -> dict[str, Any]:
    return {"id": message_id, "type": "repairs/list_issues"}


def ignore_repair(message_id: int, domain: str, issue_id: str, ignore: bool) -> dict[str, Any]:
    return {
        "id": message_id, "type": "repairs/ignore_issue",
        "domain": domain, "issue_id": issue_id, "ignore": ignore,
    }


def list_config_entries(message_id: int) -> dict[str, Any]:
    """Every integration that has been set up, with its state."""
    return {"id": message_id, "type": "config_entries/get"}


def get_translations(message_id: int, category: str, integrations: list[str]) -> dict[str, Any]:
    return {
        "id": message_id, "type": "frontend/get_translations",
        "language": "en", "category": category, "integration": integrations,
    }


def process_conversation(
    message_id: int, text: str, conversation_id: str | None = None
) -> dict[str, Any]:
    """Send text to Assist (Home Assistant's conversation agent)."""
    command: dict[str, Any] = {"id": message_id, "type": "conversation/process", "text": text}
    if conversation_id:
        command["conversation_id"] = conversation_id
    return command
