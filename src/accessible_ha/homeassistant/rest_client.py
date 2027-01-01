"""Small REST boundary for documented Home Assistant operations."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.parse import quote
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.models import ActivityEntry, Entity
from accessible_ha.homeassistant.websocket_commands import (
    call_service, execute_script, get_services, get_system_log, get_translations, process_conversation,
)


class HomeAssistantRequestError(RuntimeError):
    pass


class _NoAuthenticatedRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        raise HomeAssistantRequestError(
            "Home Assistant redirected the request. Enter its direct base address; "
            "the access token was not forwarded."
        )


urlopen = build_opener(_NoAuthenticatedRedirects()).open

REQUEST_DEADLINE_SECONDS = 60
RELOAD_TIMEOUT_SECONDS = 120
ACTION_TIMEOUT_SECONDS = 120
_CHUNK = 64 * 1024


def _read_with_deadline(response, limit: int, seconds: float) -> bytes:
    """Read a bounded body within an overall time limit.

    The socket timeout only limits each wait, so a server sending a byte every
    few seconds could otherwise hold the (uncancellable) request open for ever.
    read1 returns whatever has arrived, where read would wait for a full chunk.
    """
    deadline = time.monotonic() + seconds
    parts: list[bytes] = []
    total = 0
    while True:
        chunk = response.read1(min(_CHUNK, limit + 1 - total))
        if not chunk:
            return b"".join(parts)
        parts.append(chunk)
        total += len(chunk)
        if total > limit:
            raise HomeAssistantRequestError("Home Assistant returned an oversized REST response.")
        if time.monotonic() > deadline:
            raise HomeAssistantRequestError("Home Assistant took too long to send its response.")


class _TokenRejected(Exception):
    """Internal signal: HTTP 401, which a refreshable sign-in can recover from."""


class HomeAssistantRestClient:
    def __init__(
        self,
        connection: ConnectionSettings,
        access_token: str,
        token_refresher: Callable[[], str] | None = None,
    ) -> None:
        self.connection = connection
        self._access_token = access_token
        # Filled by entity_areas() from the same registry read.
        self.hidden_entity_ids: set[str] = set()
        self.entity_categories: dict[str, str] = {}
        self.entity_platforms: dict[str, str] = {}  # the integration each entity belongs to
        # Browser sign-in tokens expire after 30 minutes; this fetches a new one.
        self._token_refresher = token_refresher

    def states(self) -> list[Entity]:
        data = self._request("GET", "/api/states")
        if not isinstance(data, list) or not all(
            isinstance(item, dict)
            and isinstance(item.get("entity_id"), str)
            and "." in item["entity_id"]
            and isinstance(item.get("state"), str)
            and isinstance(item.get("attributes", {}), dict)
            for item in data
        ):
            raise HomeAssistantRequestError(
                "Home Assistant returned an invalid entity list."
            )
        return [
            Entity(
                entity_id=item["entity_id"],
                name=str(item.get("attributes", {}).get("friendly_name") or item["entity_id"]),
                state=item["state"],
                attributes=item.get("attributes", {}),
            )
            for item in data
        ]

    def entity_areas(self) -> dict[str, str]:
        """Resolve explicit entity areas first, then inherited device areas."""
        areas, devices, entities = self._over_websocket(lambda socket: socket.commands([
            {"id": 1, "type": "config/area_registry/list"},
            {"id": 2, "type": "config/device_registry/list"},
            {"id": 3, "type": "config/entity_registry/list"},
        ]))
        if not all(isinstance(rows, list) for rows in (areas, devices, entities)):
            raise HomeAssistantRequestError("Home Assistant returned invalid area registries.")
        area_names = {row["area_id"]: row["name"] for row in areas
                      if isinstance(row, dict) and isinstance(row.get("area_id"), str)
                      and isinstance(row.get("name"), str)}
        device_areas = {row["id"]: row.get("area_id") for row in devices
                        if isinstance(row, dict) and isinstance(row.get("id"), str)}
        result = {}
        hidden: set[str] = set()
        categories: dict[str, str] = {}
        platforms: dict[str, str] = {}
        for row in entities:
            if not isinstance(row, dict) or not isinstance(row.get("entity_id"), str):
                continue
            if row.get("hidden_by"):
                hidden.add(row["entity_id"])
            if isinstance(row.get("entity_category"), str) and row["entity_category"]:
                categories[row["entity_id"]] = row["entity_category"]
            if isinstance(row.get("platform"), str):
                platforms[row["entity_id"]] = row["platform"]
            device_id = row.get("device_id")
            inherited = device_areas.get(device_id) if isinstance(device_id, str) else None
            area_id = row.get("area_id") or inherited
            if isinstance(area_id, str) and area_id in area_names:
                result[row["entity_id"]] = area_names[area_id]
        self.hidden_entity_ids = hidden
        self.entity_categories = categories
        self.entity_platforms = platforms
        return result

    def target_registries(self) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """(areas, devices) as (id, name) pairs, for choosing an action's target."""
        areas, devices = self._over_websocket(lambda socket: socket.commands([
            {"id": 1, "type": "config/area_registry/list"},
            {"id": 2, "type": "config/device_registry/list"},
        ]))
        if not isinstance(areas, list) or not isinstance(devices, list):
            raise HomeAssistantRequestError("Home Assistant returned invalid registries.")
        area_pairs = [(row["area_id"], row["name"]) for row in areas
                      if isinstance(row, dict) and isinstance(row.get("area_id"), str)
                      and isinstance(row.get("name"), str)]
        device_pairs = []
        for row in devices:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row.get("disabled_by"):
                continue
            name = row.get("name_by_user") or row.get("name")
            if isinstance(name, str) and name:
                device_pairs.append((row["id"], name))
        return (sorted(area_pairs, key=lambda pair: pair[1].casefold()),
                sorted(device_pairs, key=lambda pair: pair[1].casefold()))

    def action_descriptions(self) -> dict[str, object]:
        data = self.websocket_command(get_services(1))
        if not isinstance(data, dict):
            raise HomeAssistantRequestError(
                "Home Assistant returned an invalid action list."
            )
        return data

    def assist(self, text: str, conversation_id: str | None = None) -> tuple[str, str | None]:
        """Ask Assist; returns (what it said, conversation id to continue the chat)."""
        data = self.websocket_command(process_conversation(1, text, conversation_id))
        response = data.get("response") if isinstance(data, dict) else None
        speech = None
        if isinstance(response, dict):
            plain = (response.get("speech") or {}).get("plain") if isinstance(response.get("speech"), dict) else None
            speech = plain.get("speech") if isinstance(plain, dict) else None
        if not isinstance(speech, str):
            raise HomeAssistantRequestError("Assist did not return a reply.")
        new_id = data.get("conversation_id")
        return speech, new_id if isinstance(new_id, str) else None

    def system_information(self) -> dict[str, object]:
        data = self._request("GET", "/api/config")
        if not isinstance(data, dict):
            raise HomeAssistantRequestError(
                "Home Assistant returned invalid system information."
            )
        return data

    def error_log(self, max_lines: int = 1000) -> str:
        """The tail of home-assistant.log (the same text as Settings > System > Logs)."""
        try:
            text = self._request("GET", "/api/error_log", parse_json=False)
        except HomeAssistantRequestError as error:
            if "HTTP error 404" in str(error):
                raise HomeAssistantRequestError(
                    "This Home Assistant does not provide a log file over the API. "
                    "The warnings list is still available."
                ) from error
            raise
        lines = str(text).splitlines()
        return "\n".join(lines[-max_lines:])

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
                name=str(item.get("name") or item.get("entity_id") or "Activity"),
                message=_logbook_message(item),
                entity_id=str(item.get("entity_id") or ""),
                domain=str(item.get("domain") or ""),
                raw=item,
            )
            for item in data
        ]

    def history(self, entity_id: str, hours: int = 24) -> list[dict[str, object]]:
        """State changes for one entity over the last few hours, oldest first."""
        start = (datetime.now(timezone.utc) - timedelta(hours=hours)).replace(microsecond=0)
        path = (
            f"/api/history/period/{quote(start.isoformat(), safe=':-T')}"
            f"?filter_entity_id={quote(entity_id, safe='.')}&minimal_response&no_attributes"
            "&significant_changes_only"
        )
        data = self._request("GET", path)
        if not isinstance(data, list) or not all(isinstance(group, list) for group in data):
            raise HomeAssistantRequestError("Home Assistant returned invalid history.")
        rows = data[0] if data else []
        return [row for row in rows if isinstance(row, dict)]

    def calendar_events(self, entity_id: str, days: int = 14) -> list[dict[str, object]]:
        start = datetime.now(timezone.utc).replace(microsecond=0)
        end = start + timedelta(days=days)
        path = (
            f"/api/calendars/{quote(entity_id, safe='.')}"
            f"?start={quote(start.isoformat(), safe=':-T')}&end={quote(end.isoformat(), safe=':-T')}"
        )
        data = self._request("GET", path)
        if not isinstance(data, list):
            raise HomeAssistantRequestError("Home Assistant returned invalid calendar events.")
        return [item for item in data if isinstance(item, dict)]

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
            f"/api/services/{quote(domain, safe='')}/{quote(service, safe='')}",
            payload,
        )

    def call_developer_action(
        self, domain: str, action: str, data: dict[str, object] | None = None,
        *, return_response: bool = False,
    ) -> object:
        """Run any action, and return its response if one was asked for.

        This uses the WebSocket API because REST answers a mistake in the data
        with a bare "400: Bad Request", where this says what was wrong.
        """
        data = data or {}
        if has_template(data):
            # Only a script renders templates, which is also how Home Assistant's own page does it.
            step: dict[str, object] = {"action": f"{domain}.{action}", "data": data}
            sequence = [step]
            if return_response:
                step["response_variable"] = "action_response"
                sequence.append({"stop": "Done", "response_variable": "action_response"})
            command = execute_script(1, sequence)
        else:
            command = call_service(1, domain, action, data, return_response=return_response)
        result = self.websocket_command(command, ACTION_TIMEOUT_SECONDS)
        return result.get("response") if return_response and isinstance(result, dict) else None

    def event_types(self) -> list[tuple[str, int]]:
        """Event types something is listening for, with each one's listener count."""
        data = self._request("GET", "/api/events")
        if not isinstance(data, list):
            raise HomeAssistantRequestError("Home Assistant returned an invalid event list.")
        events = []
        for item in data:
            name = item.get("event") if isinstance(item, dict) else None
            # "*" stands for listeners to every event; it cannot be fired.
            if isinstance(name, str) and name and name != "*":
                count = item.get("listener_count")
                events.append((name, count if isinstance(count, int) else 0))
        return sorted(events, key=lambda entry: entry[0].casefold())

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
        data = self._request(
            "GET",
            f"/api/config/{quote(kind, safe='')}/config/{quote(config_id, safe='')}",
        )
        if not isinstance(data, dict):
            raise HomeAssistantRequestError("Home Assistant returned invalid UI configuration.")
        return data

    def save_ui_configuration(
        self, kind: str, config_id: str, configuration: dict[str, object]
    ) -> object:
        return self._request(
            "POST",
            f"/api/config/{quote(kind, safe='')}/config/{quote(config_id, safe='')}",
            configuration,
        )

    def delete_ui_configuration(self, kind: str, config_id: str) -> object:
        return self._request(
            "DELETE",
            f"/api/config/{quote(kind, safe='')}/config/{quote(config_id, safe='')}",
        )

    def reload_integration(self, entry_id: str) -> bool:
        """Set an integration up again, and return whether Home Assistant needs a restart to finish."""
        # Home Assistant only answers once the integration has loaded or failed.
        data = self._request(
            "POST", f"/api/config/config_entries/entry/{quote(entry_id, safe='')}/reload",
            timeout=RELOAD_TIMEOUT_SECONDS,
        )
        return isinstance(data, dict) and data.get("require_restart") is True

    def start_repair_fix(self, domain: str, issue_id: str) -> dict[str, object]:
        """Ask for the first step of a repair's fix. Steps have a type, and a flow_id to answer them with."""
        return self._repair_fix("POST", "", {"handler": domain, "issue_id": issue_id})

    def repair_fix_step(self, flow_id: str) -> dict[str, object]:
        return self._repair_fix("GET", flow_id)

    def submit_repair_fix(self, flow_id: str, answer: dict[str, object]) -> dict[str, object]:
        return self._repair_fix("POST", flow_id, answer)

    def cancel_repair_fix(self, flow_id: str) -> None:
        self._repair_fix("DELETE", flow_id)

    def _repair_fix(self, method: str, flow_id: str, payload: dict[str, object] | None = None) -> dict[str, object]:
        path = "/api/repairs/issues/fix" + (f"/{quote(flow_id, safe='')}" if flow_id else "")
        data = self._request(method, path, payload, timeout=RELOAD_TIMEOUT_SECONDS)
        if not isinstance(data, dict):
            raise HomeAssistantRequestError("Home Assistant returned an invalid repair step.")
        return data

    def _open(self, request: Request, timeout: float = 30):
        context = self.connection.ssl_context()
        if context is None:
            return urlopen(request, timeout=timeout)  # module attribute, so tests can patch it
        opener = build_opener(_NoAuthenticatedRedirects(), HTTPSHandler(context=context))
        return opener.open(request, timeout=timeout)

    def websocket_command(self, command: dict[str, object], timeout: float = 30) -> object:
        return self._over_websocket(lambda socket: socket.command(command, timeout))

    def translations(self, category: str, integrations: list[str]) -> dict[str, str]:
        """Home Assistant's English texts of one kind, such as repair issues, by key."""
        data = self.websocket_command(get_translations(1, category, integrations))
        resources = data.get("resources") if isinstance(data, dict) else None
        if not isinstance(resources, dict):
            raise HomeAssistantRequestError("Home Assistant returned invalid translations.")
        return {key: text for key, text in resources.items() if isinstance(text, str)}

    @property
    def token_renewer(self) -> Callable[[], None] | None:
        """Fetches a new access token, for browser sign-ins; None for a pasted token."""
        return None if self._token_refresher is None else self._renew_token

    def _renew_token(self) -> None:
        self._access_token = self._token_refresher()

    def _over_websocket(self, run):
        from accessible_ha.homeassistant.websocket_client import (
            HomeAssistantWebSocketClient, WebSocketTokenRejected,
        )

        try:
            return run(HomeAssistantWebSocketClient(self.connection, self._access_token))
        except WebSocketTokenRejected:
            if self._token_refresher is None:
                raise
            try:
                self._renew_token()
            except Exception as error:
                raise HomeAssistantRequestError(
                    "Your Home Assistant sign-in expired and could not be renewed. "
                    "Please sign in again."
                ) from error
            return run(HomeAssistantWebSocketClient(self.connection, self._access_token))

    def render_template(self, template: str) -> str:
        """Render a Jinja template on the server (Developer Tools > Template)."""
        text = self._request("POST", "/api/template", {"template": template}, parse_json=False)
        return str(text)

    def _request(
        self, method: str, path: str, payload: dict[str, object] | None = None,
        *, parse_json: bool = True, timeout: float = 30,
    ) -> object:
        try:
            return self._send(method, path, payload, parse_json=parse_json, timeout=timeout)
        except _TokenRejected:
            if self._token_refresher is None:
                raise self._rejected_error() from None
            try:
                self._access_token = self._token_refresher()
            except Exception as error:
                raise HomeAssistantRequestError(
                    "Your Home Assistant sign-in expired and could not be renewed. "
                    "Please sign in again."
                ) from error
            try:
                return self._send(method, path, payload, parse_json=parse_json, timeout=timeout)
            except _TokenRejected:
                raise self._rejected_error() from None

    @staticmethod
    def _rejected_error() -> HomeAssistantRequestError:
        return HomeAssistantRequestError(
            "Home Assistant rejected the token. Please check it and try again."
        )

    def _send(
        self, method: str, path: str, payload: dict[str, object] | None = None,
        *, parse_json: bool = True, timeout: float = 30,
    ) -> object:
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
            with self._open(request, timeout) as response:
                raw = _read_with_deadline(response, 32 * 1024 * 1024, REQUEST_DEADLINE_SECONDS)
                if not parse_json:
                    return raw.decode("utf-8")
                return json.loads(raw.decode("utf-8"))
        except HTTPError as error:
            if error.code == 401:
                raise _TokenRejected() from error
            reason = self._error_reason(error)
            raise HomeAssistantRequestError(
                f"Home Assistant returned HTTP error {error.code}"
                + (f": {reason}." if reason else ".")
            ) from error
        except URLError as error:
            raise HomeAssistantRequestError(
                f"Could not connect to Home Assistant: {error.reason}."
            ) from error
        except (OSError, HTTPException) as error:
            raise HomeAssistantRequestError(
                f"The Home Assistant connection failed: {error}."
            ) from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise HomeAssistantRequestError(
                "Home Assistant returned a response that was not valid JSON."
            ) from error

    def _error_reason(self, error: HTTPError) -> str:
        """Home Assistant explains rejected requests as {"message": "..."}, or {"errors": {...}} for a form.

        Without it a 400 from a service call or configuration save says nothing
        about what was wrong. The text is bounded, single-line and never
        contains the access token.
        """
        try:
            body = error.read(4096)
            data = json.loads(body.decode("utf-8"))
        except (OSError, HTTPException, UnicodeDecodeError, ValueError):
            return ""
        message = data.get("message") if isinstance(data, dict) else None
        errors = data.get("errors") if isinstance(data, dict) else None
        if isinstance(errors, dict):
            message = ", ".join(f"{name}: {problem}" for name, problem in errors.items())
        if not isinstance(message, str):
            return ""
        message = " ".join(message.split())[:300].rstrip(".")
        if self._access_token:
            message = message.replace(self._access_token, "[redacted]")
        return message


def has_template(value: object) -> bool:
    if isinstance(value, dict):
        return any(has_template(item) for item in value.values())
    if isinstance(value, list):
        return any(has_template(item) for item in value)
    return isinstance(value, str) and ("{{" in value or "{%" in value)


def entity_from_state(item: object) -> Entity | None:
    """Build an Entity from one HA state object, or None if it is malformed."""
    if not (
        isinstance(item, dict)
        and isinstance(item.get("entity_id"), str)
        and "." in item["entity_id"]
        and isinstance(item.get("state"), str)
        and isinstance(item.get("attributes", {}), dict)
    ):
        return None
    attributes = item.get("attributes", {})
    return Entity(
        entity_id=item["entity_id"],
        name=str(attributes.get("friendly_name") or item["entity_id"]),
        state=item["state"],
        attributes=attributes,
    )


def _logbook_message(item: dict[str, object]) -> str:
    message = str(item.get("message") or "").strip()
    state = str(item.get("state") or "").strip()
    if state:
        return state
    if message:
        return message
    return "changed"
