"""Small REST boundary for documented Home Assistant operations."""

from __future__ import annotations

import json
from urllib.parse import quote
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.models import ActivityEntry, Entity
from accessible_ha.homeassistant.websocket_commands import get_services, get_system_log


class HomeAssistantRequestError(RuntimeError):
    pass


class HomeAssistantRestClient:
    def __init__(self, connection: ConnectionSettings, access_token: str) -> None:
        self.connection = connection
        self._access_token = access_token

    def states(self) -> list[Entity]:
        data = self._request("GET", "/api/states")
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise HomeAssistantRequestError(
                "Home Assistant returned an invalid entity list."
            )
        return [
            Entity(
                entity_id=item["entity_id"],
                name=item.get("attributes", {}).get("friendly_name", item["entity_id"]),
                state=item["state"],
                attributes=item.get("attributes", {}),
            )
            for item in data
        ]

    def api_status(self) -> object:
        return self._request("GET", "/api/")

    def services(self) -> list[dict[str, object]]:
        return self._request("GET", "/api/services")

    def action_descriptions(self) -> dict[str, object]:
        data = self.websocket_command(get_services(1))
        if not isinstance(data, dict):
            raise HomeAssistantRequestError(
                "Home Assistant returned an invalid action list."
            )
        return data

    def system_information(self) -> dict[str, object]:
        data = self._request("GET", "/api/config")
        if not isinstance(data, dict):
            raise HomeAssistantRequestError(
                "Home Assistant returned invalid system information."
            )
        return data

    def system_log(self) -> list[dict[str, object]]:
        data = self.websocket_command(get_system_log(1))
        if not isinstance(data, list):
            raise HomeAssistantRequestError(
                "Home Assistant returned an invalid log."
            )
        return [entry for entry in data if isinstance(entry, dict)]

    def logbook(self, timestamp: str | None = None) -> list[ActivityEntry]:
        path = "/api/logbook"
        if timestamp:
            path = f"{path}/{quote(timestamp, safe=':-+T')}"
        data = self._request("GET", path)
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise HomeAssistantRequestError(
                "Home Assistant returned an invalid Logbook response."
            )
        return [
            ActivityEntry(
                when=str(item.get("when", "")),
                name=str(item.get("name", item.get("entity_id", "Activity"))),
                message=_logbook_message(item),
                entity_id=str(item.get("entity_id", "")),
                domain=str(item.get("domain", "")),
                raw=item,
            )
            for item in data
        ]

    def call_service(
        self,
        domain: str,
        service: str,
        entity_id: str,
        service_data: dict[str, object] | None = None,
    ) -> object:
        payload: dict[str, object] = {"entity_id": entity_id}
        if service_data:
            payload.update(service_data)
        return self._request(
            "POST",
            f"/api/services/{domain}/{service}",
            payload,
        )

    def call_developer_action(
        self, domain: str, action: str, data: dict[str, object] | None = None
    ) -> object:
        return self._request(
            "POST",
            f"/api/services/{quote(domain, safe='')}/{quote(action, safe='')}",
            data or {},
        )

    def fire_event(self, event_type: str, data: dict[str, object] | None = None) -> object:
        return self._request(
            "POST", f"/api/events/{quote(event_type, safe='')}", data or {}
        )

    def set_state(
        self, entity_id: str, state: str, attributes: dict[str, object] | None = None
    ) -> object:
        return self._request(
            "POST",
            f"/api/states/{quote(entity_id, safe='.')}",
            {"state": state, "attributes": attributes or {}},
        )

    def ui_configuration(self, kind: str, config_id: str) -> dict[str, object]:
        return self._request(
            "GET",
            f"/api/config/{quote(kind, safe='')}/config/{quote(config_id, safe='')}",
        )

    def save_ui_configuration(
        self, kind: str, config_id: str, configuration: dict[str, object]
    ) -> object:
        return self._request(
            "POST",
            f"/api/config/{quote(kind, safe='')}/config/{quote(config_id, safe='')}",
            configuration,
        )

    def websocket_command(self, command: dict[str, object]) -> object:
        from accessible_ha.homeassistant.websocket_client import HomeAssistantWebSocketClient

        return HomeAssistantWebSocketClient(self.connection, self._access_token).command(command)

    def _request(self, method: str, path: str, payload: dict[str, object] | None = None) -> object:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(
            f"{self.connection.base_url}{path}",
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {self._access_token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            if error.code == 401:
                raise HomeAssistantRequestError(
                    "Home Assistant rejected the token. Please check it and try again."
                ) from error
            raise HomeAssistantRequestError(
                f"Home Assistant returned HTTP error {error.code}."
            ) from error
        except URLError as error:
            raise HomeAssistantRequestError(
                f"Could not connect to Home Assistant: {error.reason}."
            ) from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise HomeAssistantRequestError(
                "Home Assistant returned a response that was not valid JSON."
            ) from error

def _logbook_message(item: dict[str, object]) -> str:
    message = str(item.get("message", "")).strip()
    state = str(item.get("state", "")).strip()
    if state:
        return state
    if message:
        return message
    return "changed"
