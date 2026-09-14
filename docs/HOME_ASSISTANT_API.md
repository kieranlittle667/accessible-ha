# Home Assistant API compatibility

The client uses a long-lived access token against the supplied base URL. HTTPS
is the default. Local HTTP needs explicit opt-in. REST requests use bearer
authentication; WebSockets authenticate before commands are sent.
Authenticated REST redirects are rejected so a token cannot be forwarded to
another address or an unencrypted endpoint. Enter the direct HA base address.

## Implemented operations

| Feature | API | Behaviour |
| --- | --- | --- |
| Entities | `GET /api/states` | Validated states; native lists and actions |
| Areas | `config/area_registry/list`, `config/device_registry/list`, `config/entity_registry/list` | One authenticated WebSocket batch; entity area overrides device area; one-minute cache |
| Entity control | `POST /api/services/{domain}/{service}` | Uses the actual number/select/button domain and supported cover commands |
| Activity | `GET /api/logbook[/timestamp]` | Ten-second polling of the selected view; newest-first incremental cache capped at 2,000 entries |
| Action descriptions | `get_services` | Native action/target/field selection |
| Action response data | Service POST with `?return_response` | Requested when service metadata advertises response support; selectable JSON result |
| States and events | `POST /api/states/{entity_id}`, `POST /api/events/{event_type}` | Explicit developer operations |
| Dashboards | `lovelace/dashboards/list`, `lovelace/config`, `lovelace/config/save` | Adds implicit Overview when missing; YAML entries read-only |
| Scripts | `config/entity_registry/get`, UI config REST endpoints | Registry `unique_id` identifies the configuration even after an entity rename |
| Automations | UI config REST endpoints | Requires the automation's configuration ID |
| Configuration validation | `validate_config` | Checks automation trigger/condition/action lists and script sequences before saving |
| System information / logs | `GET /api/config`, `system_log/list` | Read-only Administration items |

## Error handling and refresh

WebSocket commands require positive, increasing IDs. The client matches both
the response ID and result type, uses a 30-second response deadline per batch,
and closes the connection after completion or failure. REST requests have a
30-second socket timeout. Invalid payloads, rejected tokens, closed connections,
timeouts and transport errors produce messages usable by the native interface.
Mutating operations are never automatically replayed.

Entity and Logbook refreshes use polling, not a persistent event subscription.
Only the selected view is polled. Minimising pauses polling; restoring or
pressing Refresh schedules background work. Lists retain the selected logical
item. Entity actions complete asynchronously and schedule a refresh. Background
results from an old connection do not replace the current connection's state.

Registry failures do not prevent entity browsing. Cached areas remain available,
or entities appear as Unassigned until metadata can be read. Registry metadata
may lag area changes by up to a minute while entity views are active.

## Limits

- UI configuration, registry and Lovelace endpoints are used by HA's frontend
  but are less stable than the public REST API. Server permissions and YAML
  storage can restrict editing. Full configuration validation still occurs on
  the save endpoint; part validation is not a substitute for it.
- Automatically generated dashboards without saved configuration can report
  that no configuration exists. This client does not take ownership implicitly.
- OAuth helpers and event-subscription message builders exist, but browser login
  and continuous WebSocket subscriptions are not integrated into the UI.
- Integration setup, Supervisor/add-on management and guided configuration
  creation/deletion are not implemented. Demo operations only modify sample data.
- Device- and area-based developer targets can be supplied as additional service
  data; the native target picker currently selects one entity. Custom selectors
  use text fields rather than integration-specific native controls.
- A network timeout can occur after HA accepted an action. Check its state before
  repeating a command.

## Verification references

Protocol review on 14 September 2026 used the official
[WebSocket API](https://developers.home-assistant.io/docs/api/websocket/),
[REST API](https://developers.home-assistant.io/docs/api/rest/), and HA Core's
[Lovelace implementation](https://github.com/home-assistant/core/tree/dev/homeassistant/components/lovelace)
and [script implementation](https://github.com/home-assistant/core/blob/dev/homeassistant/components/script/__init__.py).
Automated tests use mock responses and native wxPython dialogs. They do not
establish compatibility with every live HA version or custom integration.
