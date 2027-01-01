# Home Assistant API compatibility

The client uses a bearer token against the supplied base URL: either a
long-lived access token, or an access token obtained by browser sign-in
(OAuth, loopback redirect on 127.0.0.1) and renewed from a stored refresh token
when Home Assistant answers 401. HTTPS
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
| Activity | `GET /api/logbook[/timestamp]` | Polled every ten seconds while Logbook is open; newest-first incremental cache capped at 2,000 entries |
| Action descriptions | `get_services` | Native action/target/field selection |
| Developer actions | `call_service`, or `execute_script` if the data has a template | WebSocket, because REST doesn't say why it rejected an action; two-minute deadline; `execute_script` needs an administrator account |
| Action names and descriptions | `frontend/get_translations` (`services`) | Labels for an action and its fields; optional |
| Action response data | `return_response`, or a script's response variable | Requested when service metadata advertises response support; shown as YAML |
| Event list | `GET /api/events` | Event types with listeners, shown in the Events tool |
| States and events | `POST /api/states/{entity_id}`, `POST /api/events/{event_type}` | Explicit developer operations |
| Dashboards | `lovelace/dashboards/list`, `lovelace/config`, `lovelace/config/save` | Adds implicit Overview when missing; YAML entries read-only |
| Scripts | `config/entity_registry/get`, UI config REST endpoints | Registry `unique_id` identifies the configuration even after an entity rename |
| Automations | UI config REST endpoints | Requires the automation's configuration ID |
| Configuration validation | `validate_config` | Checks automation trigger/condition/action lists and script sequences before saving |
| System information / logs | `GET /api/config`, `system_log/list` | Read-only Administration items |
| Live state | `subscribe_events` (`state_changed`) | One persistent socket, auth then one subscription plus pings; reconnects with backoff |
| Full log | `GET /api/error_log` | Size-bounded; shown in Administration |
| Traces | `trace/list`, `trace/get` | Automation and script run traces |
| Run / toggle / delete | `automation.trigger`, `script.turn_on`, `*.turn_on/off`, `DELETE /api/config/{kind}/config/{id}` | Lifecycle controls; deletion asks first |
| Notifications / repairs | `persistent_notification/get`, `persistent_notification.dismiss`, `repairs/list_issues`, `repairs/ignore_issue` | Administration sections |
| Fixing repairs | `POST /api/repairs/issues/fix`, then `GET`, `POST` or `DELETE` on `/{flow_id}` | Works through forms, menus and progress steps; steps on a website or with sections are left to Home Assistant; needs an administrator account |
| Clearing warnings | `system_log.clear` | Empties the whole list, as Home Assistant can't remove one entry |
| Integrations with problems | `config_entries/get`, `POST /api/config/config_entries/entry/<entry_id>/reload` | Administration section |
| Templates | `POST /api/template` | Developer Tools template tester |
| History | `GET /api/history/period/{timestamp}` | Per-entity recent changes |
| Calendars | `GET /api/calendars/{entity_id}` | Upcoming events (next 14 days) |
| Assist | `conversation/process` | Ask Assist dialog |
| Hidden / diagnostic entities | entity registry `hidden_by`, `entity_category` | Filtered from lists unless shown |
| Developer targets | area and device registries | Area and device targets in action calls |
| Browser sign-in | `/auth/authorize`, `/auth/token` | Authorisation code and refresh-token grants |

## Error handling and refresh

WebSocket commands require positive, increasing IDs. The client matches both
the response ID and result type, uses a 30-second response deadline per batch
(two minutes for developer actions),
and closes the connection after completion or failure. REST requests have a
30-second socket timeout. Invalid payloads, rejected tokens, closed connections,
timeouts and transport errors produce messages usable by the native interface.
Mutating operations are never automatically replayed.

Entity changes are pushed over the `state_changed` subscription while it is
connected; the selected view is also refreshed every 60 seconds as a safety
net. If the subscription is lost, polling returns to every ten seconds. Logbook
isn't pushed, so it's always polled every ten seconds. Only the selected view is
polled. Minimising pauses polling; restoring or pressing Refresh schedules
background work. Lists retain the selected logical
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
- Automated tests use mocks, including for browser sign-in and the live
  subscription.
- Integration setup and Supervisor/add-on management are not implemented.
  Automations and scripts are created and edited as JSON, with no guided editor.
  Demo operations only modify sample data.
- Area and device targets are available in Developer Tools; other screens
  act on one entity. Yes/no, single choice and media selectors have native
  controls. Other selectors use text fields.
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
