# Home Assistant: technical

How the `ha` provider connects to Home Assistant, turns its entities into normalized resources, turns semantic actions into service calls, and how the editor's entity picker gets its catalog. The reasoning is in [DESIGN.md §5.5](../DESIGN.md#55-home-assistant-connection) to [§5.8](../DESIGN.md#58-home-assistant-action-mapping) and the token policy in [§12](../DESIGN.md#12-security); the routes and their payloads are specified in [API.md](../API.md#home-assistant); the provider boundary this adapter implements is in [providers-technical.md](providers-technical.md) and [ADR-3](../decisions/architecture.md#adr-3-integrations-are-providers-behind-a-neutral-core).

Code: `firmware/components/slate_ha/` (`slate_ha.c` the connection, routes and catalog relay; `slate_ha_entities.c` the entity cache and state mapping; `slate_ha_actions.c` the action mapping and result correlation) and `editor/src/lib/ha.ts` (the catalog join). The editor's client calls live in `editor/src/lib/api.ts` (`DeviceClient`), owned by the editor documents.

## Data flow

### Start-up

`firmware/main/main.c` calls `slate_ha_init()` after the state store and the API exist, and `slate_ha_start()` once Wi-Fi and the mDNS responder are up. A failure of either is logged and the panel continues without Home Assistant.

`slate_ha_init()`:

1. `slate_ha_entities_init()` creates the entity cache lock; `slate_ha_action_tracker_init()` allocates the correlation table (`SLATE_STATE_MAX_RESOURCES` = 256 entries, PSRAM preferred).
2. Creates the manager queue (`s_commands`, depth 8) and the configuration queue (`s_config_jobs`, depth 2), and two tasks: `slate_ha` (`manager_task`, 6144 B stack, priority 5) and `slate_ha_cfg` (`configure_task`, 6144 B, priority 5).
3. Registers the state provider `ha` (`SLATE_HA_PROVIDER_ID`) with `provider_subscribe`, and sets its status to `offline` if a token is stored, otherwise `unconfigured`.
4. Registers the action provider `ha` with `provider_action_dispatch`.
5. Registers six device-token routes: `GET`, `POST`, `DELETE /api/v1/ha`, `GET /api/v1/ha/discover`, and `POST`, `GET /api/v1/ha/catalog`.

`slate_ha_start()` registers `wifi_event` on `SLATE_WIFI_EVENT`, then reads `slate_wifi_status()` and queues `CMD_WIFI_UP` or `CMD_WIFI_DOWN`, so a connection event that raced start-up is not missed.

### The manager task

All transport work runs on `manager_task`, which serializes `manager_command_t` messages from the queue. The WebSocket event handler, the HTTP handlers and the action bus only post commands to it.

| Command | Posted by | What the manager does |
|---|---|---|
| `CMD_WIFI_UP` | `wifi_event` | Starts the connection if there is none and it is not blocked; otherwise resets the backoff to 1 s |
| `CMD_WIFI_DOWN` | `wifi_event` | Marks the connection unauthenticated, fails a pending catalog stage and pending actions (`wifi_disconnected`), sets `offline` when a token is stored and was not rejected |
| `CMD_RELOAD` | `configure_task`, `disconnect_handler` | Fails pending actions (`credentials_reloaded`), destroys the connection, clears the block, starts again with the stored credentials, or sets `unconfigured`/`offline` without Wi-Fi |
| `CMD_AUTH_OK` | WebSocket handler | Marks the connection authenticated and calls `connection_resubscribe()` |
| `CMD_AUTH_INVALID` | WebSocket handler | Blocks the connection, fails pending actions (`authentication_rejected`), destroys it, sets `error` |
| `CMD_PROTOCOL_ERROR` | WebSocket handler | Same as above with `protocol_error` |
| `CMD_RESUBSCRIBE` | `provider_subscribe` | Calls `connection_resubscribe()` |
| `CMD_ACTION`, `CMD_ACTION_RESULT`, `CMD_CLEAR_ACTIONS` | action bus, WebSocket handler | See [Actions](#actions) |
| `CMD_CATALOG_REQUEST` | `catalog_start_handler` | See [The picker's catalog](#the-pickers-catalog) |

Each connection has a `generation`, incremented by `connection_start()`. Commands that come from a connection's event handler carry its generation, and the manager ignores those from an older one.

### Connection and authentication

`connection_start()` reads the URL and token through `slate_store_ha_url_get()` and `slate_store_ha_token_get()`, converts the URL with `websocket_uri()` (`http` to `ws`, `https` to `wss`, trailing slashes removed, `/api/websocket` appended), and starts an `esp_websocket_client` (task `slate_ha_ws`, 6144 B stack, 1024 B receive buffer, ping every 15 s with a 30 s pong timeout, TCP keep-alive, 10 s network timeout, certificates checked against the ESP-IDF certificate bundle). Status becomes `connecting`.

`main_event` handles the client's events:

1. `WEBSOCKET_EVENT_BEFORE_CONNECT` counts connection attempts within one connect. A second one means the client followed an HTTP redirect; on `WEBSOCKET_EVENT_CONNECTED` after a redirect the handler logs, sets `error` and posts `CMD_PROTOCOL_ERROR` before any frame is read, so the token is never sent to the redirect target.
2. Data frames are reassembled by `payload_append()` into a buffer that grows to at most `MAIN_MESSAGE_MAX` (512 KB), PSRAM preferred, across TCP chunks and continuation frames. Ping, pong and close frames are skipped.
3. `auth_required` is answered by `send_auth()`, which builds `{"type":"auth","access_token":…}` and wipes the frame and the cJSON string with `explicit_bzero` afterwards. Once a token was rejected, it is not sent again on that connection.
4. `auth_ok` resets the backoff index and the client's reconnect timeout to 1 s and posts `CMD_AUTH_OK`.
5. `auth_invalid` sets `auth_rejected`, sets `error` and posts `CMD_AUTH_INVALID`. The block (`s_auth_blocked`) holds until `CMD_RELOAD`, that is until `POST /ha` stores tested credentials or `DELETE /ha` removes them. It is held in RAM, so a reboot tries the stored token once more.
6. `result` and `event` frames are routed by their `id`: see below.

### Reconnect

The client reconnects by itself (`disable_auto_reconnect = false`, `enable_close_reconnect = true`). On `WEBSOCKET_EVENT_DISCONNECTED` or `WEBSOCKET_EVENT_CLOSED` the handler sets the next reconnect timeout from `BACKOFF_MS` (1000, 2000, 4000, 8000, 15000, 30000 ms; `backoff_at()` and `backoff_next()` stay on 30000 after the last). `WEBSOCKET_EVENT_ERROR` does not advance the sequence, because a transport failure emits it before `DISCONNECTED` and one outage must consume one step. Any of the three:

- discards a partly assembled message and clears the subscription id;
- if the connection was authenticated, calls `slate_action_provider_unavailable("ha", "transport_disconnected")` once and posts `CMD_CLEAR_ACTIONS`, which clears the correlation table and fails a pending catalog stage;
- sets `offline` unless the token was rejected.

The next `BEFORE_CONNECT` sets `connecting`. While the provider is anything but `online` or `degraded`, the state store presents every `ha` resource that already has a snapshot as stale; see [providers-technical.md](providers-technical.md).

### Subscription

The state store calls `provider_subscribe()` with the exact set of `ha` resource ids the active configuration binds, on every configuration rebuild. `slate_ha_entities_bind()` validates the set (at most 256 ids, none empty, longer than `SLATE_RESOURCE_ID_MAX` or duplicated) and replaces the cache only when membership changed; a reordered set is no change, and an entity that stays keeps its cached state. A resubscription is queued (one at a time, through `s_resubscribe_queued`) when membership changed, or when the connection is authenticated but the current subscription is not healthy (`subscription_is_current()`: status `online`, and a subscription exists exactly when ids are bound). The second case is how a provider in `error` after a malformed diff recovers on the next configuration rebuild.

`connection_resubscribe()`:

1. Sends `unsubscribe_events` for the previous subscription, if any.
2. With no bound ids, sends nothing, because Home Assistant reads an empty `entity_ids` as every entity, and sets `online`.
3. Otherwise calls `slate_ha_entities_prepare_subscription()`, which marks every bound entity absent and publishes each as unavailable while keeping its last normalized values and category; then sends `{"id":N,"type":"subscribe_entities","entity_ids":[…]}`, remembers `N` as the subscription id and sets `online`.

A `result` frame for the subscription id with `success` other than `true` logs Home Assistant's error code, clears the subscription id and sets `error`. An `event` frame for the subscription id goes to `slate_ha_entities_process_event()`, which expands the compressed diff: `a` (entities added, full state), `c` (changes: `+` fields to set, `-` with `a` attribute names to remove) and `r` (removed entity ids). An entity is updated under the cache lock, normalized, and the copy is published with `slate_state_publish()` outside the lock. Ids that are not in the cache are skipped. A diff whose `a`, `c` or `r` has the wrong JSON type is refused and sets `error`, because skipping a compressed diff leaves every later snapshot in doubt. An entity in `r` is kept unavailable with its last values.

### State mapping

`normalize_entity()` maps the cached raw state (`raw_state`, at most 31 characters; a numeric parse happens before truncation) and the attributes it tracks onto [DESIGN.md §5.2](../DESIGN.md#52-normalized-resources-and-state). The name is `friendly_name`; the firmware publishes no `area`. Any domain other than the five below is not published.

| Domain | `kind` | Available when the state is | State | Capabilities |
|---|---|---|---|---|
| `light` | `light` | `on`, `off` | `on`; `brightness` = round(`brightness` × 100 / 255) for 0–255; `color_temperature` from `color_temp_kelvin`, else 1 000 000 / `color_temp` (mireds) | `toggle`, `set_power`; `set_brightness` (max 100) when `supported_color_modes` holds any mode but `onoff` and `unknown`, or is absent while `brightness` is present; `set_color_temperature` when a `color_temp` mode or a colour temperature attribute is present, with the range from `min/max_color_temp_kelvin`, else from `max/min_mireds`, else 0–0 |
| `cover` | `cover` | `open`, `closed`, `opening`, `closing`, `stopped` | `position` from `current_position` (0–100), else 100 for `open` and 0 for `closed`, else the last one; motion `opening`, `closing` or idle | from `supported_features`: `open` (bit 0), `close` (bit 1), `stop` (bit 3), `toggle` when both open and close are set |
| `sensor` | `sensor` | anything but `unavailable` | numeric `value` when the whole state parses as a finite number, otherwise `text` (`unknown` if empty); `unit` from `unit_of_measurement`; `measurement` from `device_class` `temperature`, `humidity`, `pressure` or `power`; `category` from `device_class` | none |
| `binary_sensor` | `sensor` | `on`, `off` | `text` from `binary_sensor_text()`: the `device_class` phrasing, `On`/`Off` without one; no unit, no measurement; `category` from `device_class` | none |
| `scene` | `scene` | anything but `unavailable` | none | `activate` |

- While an entity is not available, its last normalized state and capabilities are kept and published with `available: false`.
- The phrasings are `k_binary_phrasings` and the categories `k_categories` in `slate_ha_entities.c`. Their documented tables are in [CONFIGURATION.md](../CONFIGURATION.md#which-home-assistant-entities-can-be-bound); [invariant 8](../invariants.md) holds the two in step.
- `category` is computed whenever the entity is present, whatever its state, and is not cleared when a resubscription or a removal clears the attributes, so a tile keeps its icon while it waits.
- `slate_ha_entities_normalize_full_state()` applies the same mapping to one `get_states` object. Only the self-test calls it.

### Actions

The action bus checks a request against the resource's capabilities before it calls `provider_action_dispatch()` ([invariant 1](../invariants.md)). That function refuses the request with `ESP_ERR_INVALID_STATE` while the connection is not authenticated, copies it with `slate_ha_action_request_copy()` (which rejects another provider, an unsupported domain, a malformed value, and an action the domain does not take), and posts `CMD_ACTION`; a full queue returns `ESP_ERR_TIMEOUT`. The bus marks a refused dispatch failed at once.

On the manager, `connection_send_action()` takes the next command id (`next_command_id()`, 1 to `INT32_MAX`, wrapping), builds the frame with `slate_ha_action_frame()`, records `generation`, command id and bus id with `slate_ha_action_track()`, and sends it:

| Resource | Action | `call_service` |
|---|---|---|
| `light.*` | `toggle` | `light.toggle` |
| `light.*` | `set_power` | `light.turn_on` or `light.turn_off` |
| `light.*` | `set_brightness` 0–100 | `light.turn_on` with `service_data.brightness_pct` |
| `light.*` | `set_color_temperature` 1–32767 | `light.turn_on` with `service_data.color_temp_kelvin` |
| `cover.*` | `toggle`, `open`, `stop`, `close` | `cover.toggle`, `cover.open_cover`, `cover.stop_cover`, `cover.close_cover` |
| `scene.*` | `activate` | `scene.turn_on` |

The target is always `{"entity_id": <resource>}`. `set_position` is not mapped. A `result` frame whose id is not the subscription's is parsed by `slate_ha_action_result_fields()` and posted as `CMD_ACTION_RESULT`; `complete_bus_action()` looks the id up with `slate_ha_action_take()` and calls `slate_action_result()`. Success means only that Home Assistant accepted the call; the state change arrives through the subscription. A failure carries a reason: `unauthorized` when the code is `unauthorized` or when it is `home_assistant_error` with the message `Unauthorized` (what a read-only account gets), otherwise Home Assistant's error code, `unknown_error` without one, and `invalid_result` when `success` is not a boolean.

A correlation lives `ACTION_CORRELATION_US` (3.5 s), half a second longer than the bus waits, and is removed when its result is taken, so a late or repeated result finds nothing ([invariant 3](../invariants.md)). A result from an older generation does not match. Every disconnect, Wi-Fi loss, reload, rejection and protocol error clears the table and calls `slate_action_provider_unavailable()` so pending actions fail at once ([invariant 2](../invariants.md)).

### Configuring credentials

`configure_handler()` (`POST /ha`) reads a body shorter than `BODY_MAX` (736 B), checks `url` and `token` (present, URL shorter than `SLATE_HA_URL_MAX_LEN` = 128, token shorter than `SLATE_HA_TOKEN_MAX_LEN` = 512, URL accepted by `websocket_uri()`: scheme `http` or `https`, a host, no user info, query or fragment, no port 0, no control characters or spaces), wipes the body and the parsed strings, and hands a `configure_job_t` to `configure_task` through `httpd_req_async_handler_begin()`, so the HTTP server task does not wait on Home Assistant.

`configure_task` runs `test_credentials()`: a separate client (task `ha_test_ws`, auto-reconnect off, 8 s network timeout) that waits up to `CONNECT_TEST_TIMEOUT_MS` (12 s) for `auth_ok`, `auth_invalid`, a transport failure or a protocol fault (a redirect, or a frame `message_append()` refuses as malformed or oversized). A reply that is not JSON or has no `type` ends nothing: the test runs on to the 12 s limit. Only `auth_ok` stores the pair with `slate_store_ha_set()` (one NVS commit) and posts `CMD_RELOAD`, waiting on a task notification until the manager has restarted the connection; then it answers `204`. The live connection and stored credentials are untouched by every other outcome.

`disconnect_handler()` (`DELETE /ha`) hands a `configure_job_t` with `clear` set to the same `configure_task`, so it waits behind any test already queued and cannot overtake one sent before it. The worker's `run_clear()` calls `slate_store_ha_clear()`, posts `CMD_RELOAD` (which ends at `unconfigured`) and waits for it like a stored test does, then answers `204`. If `slate_store_ha_clear()` fails, `run_clear()` logs `W slate_ha: disconnect: credentials only partly erased`, reloads all the same, so the connection follows whatever key is left, and answers `500 store_failed`. A full queue answers `503 ha_busy` before anything is erased. `slate_store_ha_clear()` attempts both keys before it reports, so `500 store_failed` can leave either one erased. `configuration_handler()` (`GET /ha`) returns whether a token is stored and the URL, never the token.

`discovery_handler()` (`GET /ha/discover`) runs `discover_instances()`: an mDNS PTR query for `_home-assistant._tcp` (3 s, at most 8 results) on the responder `slate_mdns` owns. An answer is kept only when its `internal_url` TXT value is a URL `websocket_uri()` accepts; the scheme is never guessed from the port. `name` is `location_name`, else the instance name, else `Home Assistant`; `uuid` is the TXT `uuid` or empty. Duplicates by `uuid` or URL are dropped.

### The picker's catalog

The editor builds its entity list in the browser, because the full catalog is hundreds of kilobytes; the firmware only relays four fixed read commands over the authenticated connection.

1. `DeviceClient.resources('ha')` returns the session cache (`haCatalogCache`, keyed by origin and token) at once if it has one, and starts one background refresh when it is older than `HA_CATALOG_REFRESH_MS` (5 min). `configureHomeAssistant()` and `disconnectHomeAssistant()` drop the cache.
2. `fetchHomeAssistantResources()` requests the stages in order: `entities` (`config/entity_registry/list_for_display`), `devices` (`config/device_registry/list`), `areas` (`config/area_registry/list`), `states` (`get_states`). A failed registry stage is replaced by an empty one, so the list loses its areas but not its entities; a failed `states` stage fails the catalog.
3. Per stage, `homeAssistantCatalogStage()` sends `POST /ha/catalog {"stage":…}` and polls `GET /ha/catalog?request=N` every 200 ms, at most 150 times, until it gets the result frame.
4. On the panel, `catalog_start_handler()` refuses an unknown stage and an unauthenticated connection, allows one request at a time (`s_catalog`, states `CATALOG_IDLE`, `PENDING`, `READY`, `FAILED`), and posts `CMD_CATALOG_REQUEST`; `connection_send_catalog()` sends `{"id":N,"type":<command>}`. When a complete message arrives, `main_event` reads only its top-level `id` with `raw_command_id()`, and `catalog_accept()` takes ownership of the raw buffer without parsing it. `catalog_result_handler()` hands that buffer out once, as `application/json`, and resets the relay. A request older than `CATALOG_TIMEOUT_US` (30 s) fails as `catalog_timeout` on the next read and is reset on the next start; a response that arrives after its request failed is dropped by `stale_command_id` rather than parsed.
5. `assembleHaResources()` in `editor/src/lib/ha.ts` joins the four payloads: entity id to device id and area id (the compressed `ei`, `di`, `ai` keys, or the long names), device id to area id, area id to name. For each `get_states` entry in a supported domain it emits a `Resource` with `provider: 'ha'`, the `kind` of the table above (`resourceKind()`), `name` from `friendly_name`, `area` from the entity's area or else its device's, `available` by the same per-domain rule as the firmware (`resourceAvailable()`), and empty `state`. Entities of other domains are dropped.

`ResourcePicker` (editor) filters the list by the tile's type and shows it; the binding stores only `provider` and `resource`. After publishing, the panel subscribes to exactly those ids, as above.

## Interfaces

- `slate_ha_init(void)`, `slate_ha_start(void)` in `include/slate_ha.h`, and `SLATE_HA_PROVIDER_ID` (`"ha"`). `slate_ha_selftest(void)` exists only with `SLATE_HA_SELFTEST`.
- Private: `slate_ha_entities.h` (`slate_ha_entities_bind`, `_append_ids`, `_prepare_subscription`, `_process_event`, `_normalize_full_state`) and `slate_ha_actions.h` (`slate_ha_action_request_copy`, `_frame`, `_result_fields`, `_tracker_init`, `_track`, `_take`, `_clear`).
- Routes, all with the device token: `GET`, `POST`, `DELETE /api/v1/ha`; `GET /api/v1/ha/discover`; `POST`, `GET /api/v1/ha/catalog`. Payloads in [API.md](../API.md#home-assistant).
- Editor: `assembleHaResources(payloads: HaCatalogPayloads): Resource[]` in `editor/src/lib/ha.ts`; `DeviceClient.haConfiguration()`, `discoverHomeAssistant()`, `configureHomeAssistant(url, token)`, `disconnectHomeAssistant()` and `resources('ha')` in `editor/src/lib/api.ts`.

## Configuration

There is no Kconfig option. The URL and token are stored by `slate_store` in NVS (`SLATE_KEY_HA_URL`, `ha_url`; the token's key is private to `slate_store`, readable only through `slate_store_ha_token_get()`), written by `POST /ha` and erased by `DELETE /ha` or a factory reset.

Compile-time constants in `slate_ha.c`: `BACKOFF_MS`; `CONNECT_TEST_TIMEOUT_MS` 12000; `MAIN_MESSAGE_MAX` 512 KB; `AUTH_REPLY_MAX` 1024 (the client receive buffer and the test's reply limit); `MANAGER_QUEUE_DEPTH` 8; `CONFIG_QUEUE_DEPTH` 2; `DISCOVERY_TIMEOUT_MS` 3000; `DISCOVERY_MAX_RESULTS` 8; `CATALOG_TIMEOUT_US` 30 s; `CATALOG_BODY_MAX` 64. In `slate_ha_actions.c`: `ACTION_CORRELATION_US` 3.5 s. In `editor/src/lib/api.ts`: `HA_CONFIGURATION_TIMEOUT_MS` 20000 for `POST /ha`, `HA_CATALOG_REFRESH_MS` 5 min.

Build flag: `-DSLATE_HA_SELFTEST=1` compiles the self-tests below and runs them at boot from `main.c`; see [the testing guide](../guides/testing.md#firmware-self-tests).

## Failure modes

### Through the API

| Route | Status and code | Cause |
|---|---|---|
| `POST /ha` | `400 empty_body`, `400 truncated` | No body, or the connection closed mid-body, or the body had not all arrived 5 s after `read_body` started reading it (`slate_api_recv_body()`) |
| `POST /ha` | `413 too_large` | Body of 736 B or more |
| `POST /ha` | `400 invalid_json`, `url_required`, `token_required`, `url_too_long`, `token_too_long`, `bad_url` | Shape checks, in that order |
| `POST /ha` | `422 ha_auth_invalid` | Home Assistant answered `auth_invalid` |
| `POST /ha` | `502 ha_unreachable` | No `auth_ok` within 12 s: connection or TLS failure, a redirect, a malformed reply, or no memory for the test |
| `POST /ha` | `503 ha_busy` | Two configuration jobs already waiting behind the one being tested |
| `POST /ha` | `500 store_failed`, `500 reload_failed` | NVS write failed; the reload command could not be queued after storing |
| `DELETE /ha` | `500 store_failed`, `500 reload_failed` | NVS erase failed, the provider reloaded with what is left; the reload command could not be queued after erasing |
| `DELETE /ha` | `503 ha_busy` | Two configuration jobs already waiting; nothing was erased |
| `GET /ha/discover` | `503 discovery_unavailable` | The mDNS responder is not running, or the query failed |
| `POST /ha/catalog` | `400 catalog_stage_invalid` | `stage` is not `entities`, `devices`, `areas` or `states` |
| `POST /ha/catalog` | `409 provider_unavailable` | Not authenticated to Home Assistant (unconfigured, offline, rejected) |
| `POST /ha/catalog` | `409 catalog_busy` | Another stage started less than 30 s ago and is in flight, or its `READY` or `FAILED` result has not yet been read by `GET /ha/catalog` |
| `POST /ha/catalog` | `503 ha_busy` | Manager queue full |
| `GET /ha/catalog` | `400 catalog_request_required` | No numeric `request` |
| `GET /ha/catalog` | `404 catalog_request_not_found` | Not the current request: already read, reset or never issued |
| `GET /ha/catalog` | `502 catalog_timeout` | 30 s passed without a response |
| `GET /ha/catalog` | `502 ha_unavailable` | The connection dropped, Wi-Fi went down, or the command could not be sent |
| any | `500 out_of_memory` | An allocation failed in the handler |

A Home Assistant result with `success: false` is returned as is with `200`; the editor turns it into `ha_catalog_failed`. A response larger than 512 KB cannot be assembled: the frame is discarded, the provider goes to `error`, and the stage ends in `catalog_timeout`.

### In the editor

The Integrations dialog (`editor/src/ui/IntegrationsDialog.tsx`, `haError()`) maps `ha_auth_invalid` to `Home Assistant rejected this token.`, `ha_unreachable` to `The panel could not reach Home Assistant at this URL.`, `bad_url` to `Enter an http:// or https:// Home Assistant URL.`, a 20 s silence (`unreachable`) to `The panel stopped answering while testing the connection.`, and any other code to `Home Assistant could not be configured (<code>).`. A disconnect (`haDisconnectError()`) maps `unreachable`, which is a refused connection or DNS failure as well as a 40 s silence, to `The panel did not confirm the disconnect. If it received it, it may still finish; close and reopen Integrations to check.` and any other code to `Home Assistant could not be disconnected. (<code>)`; `disconnectHomeAssistant()` drops the cached catalog whatever the answer. The picker (`ResourcePicker.tsx`, `resourceError()`) shows `The Home Assistant catalog is unavailable (<code>).`, except that the relay's `provider_unavailable` while the provider's status is `unconfigured` shows `Home Assistant is not configured on this panel yet. Open Integrations to connect it.` The full list of sentences is in [home-assistant-user.md](home-assistant-user.md#when-the-connection-fails).

### On the panel

| Provider status | Cause | Leaves it |
|---|---|---|
| `unconfigured` | No token stored | `POST /ha` |
| `connecting` | Connection attempt under way | `auth_ok` (`online`) or a failure |
| `online` | Authenticated and subscribed, or authenticated with nothing bound | |
| `offline` | A token is stored but no connection has started yet (boot, or a reload without Wi-Fi); Wi-Fi down; socket closed; the client could not be created or started; the `subscribe_entities` frame could not be sent | The next successful connection |
| `error` | Token rejected; redirect refused; malformed or oversized frame; JSON that does not parse or has no `type`; a malformed entity diff; subscription refused; the subscription could not be prepared or queued | Rejection and redirect: new credentials or a reboot. The others: the next resubscription, which a configuration rebuild or a reconnect triggers |

After a refused redirect followed by a Wi-Fi loss the status reads `offline` but the panel does not reconnect until credentials are re-entered or it reboots, because the block is not tied to the status.

Action failure reasons that reach `slate_action` (logged there as `ha action <id> failed: <reason>` or `provider ha unavailable: <reason>`): `unauthorized`, Home Assistant's own error code, `unknown_error`, `invalid_result`, `transport_unavailable`, `too_many_actions` (256 actions awaiting a result), an `esp_err_t` name if the frame could not be built, and for pending actions `transport_disconnected`, `wifi_disconnected`, `credentials_reloaded`, `authentication_rejected`, `protocol_error`.

### In the log

Tags `slate_ha` and `slate_ha_entities`; `%s` and `%u` stand for the value printed.

- Credentials: `Home Assistant rejected the stored token; waiting for new credentials` (E); `refusing to resend a rejected Home Assistant token` (W); `could not send Home Assistant authentication frame` (W); `refusing redirected Home Assistant WebSocket endpoint` (E): the URL now redirects; configure the final address.
- Malformed traffic: `discarding malformed or oversized Home Assistant frame` (W), also seen when a catalog response passes 512 KB; `could not parse Home Assistant JSON payload` (E); `Home Assistant JSON payload has no message type` (E); `discarding malformed HA entity diff: %s` (W).
- Subscription: `Home Assistant refused entity subscription %u: %s` (E), with Home Assistant's error code; `could not establish Home Assistant entity subscription` (W); `configuration-driven HA resubscription failed` (W); `could not retire HA subscription %u: %s` (W); `no memory to mark a new subscription unavailable` (W); `discarding mapped state for %s: %s` (W), the store refused a snapshot.
- Queues and actions: `manager queue full; dropped command %d` (W); `manager queue full; action result %u will time out` (W); `could not send HA action %u: %s` (W); `could not relay Home Assistant catalog stage %u: %s` (W).
- Start-up: `semantic action dispatch unavailable: %s` (E); `Home Assistant discovery unavailable: the mDNS responder is not running` (W); from `main` (tag `slate`): `Home Assistant provider degraded: %s — continuing` and `Home Assistant network lifecycle unavailable: %s — continuing` (E).

## Tests

Host: `editor/tests/ha.test.ts` covers `assembleHaResources()`: a `binary_sensor` is offered as a `sensor`; it is available only for `on`/`off` while a `sensor` keeps `unknown` as a value; other domains such as `automation` are dropped. Two of its tests read `slate_ha_entities.c` and `docs/CONFIGURATION.md` and enforce [invariant 8](../invariants.md): `the documented binary_sensor phrasings are exactly the firmware ones` and `the documented device_class icons are exactly the firmware ones`. Run with the editor tests, see [the testing guide](../guides/testing.md#editor-tests).

Firmware: `SLATE_HA_SELFTEST` runs `slate_ha_selftest()`, which also calls `slate_ha_entities_selftest()` and `slate_ha_actions_selftest()`. CI compiles it in the `firmware (development)` job (`.github/workflows/ci.yml`) and does not run it; running it needs a panel.

- `slate_ha.c`: URL conversion and its refusals (scheme, fragment, bad or zero port, user info); reassembly across TCP chunks and continuation frames; command id bounds and the raw top-level id scan; the catalog relay accepting only its four stages; the resubscription health check; the backoff sequence and ceiling.
- `slate_ha_entities.c`: binding, reordering without resubscription, duplicate refusal; expansion of added, changed and removed entities; light, cover, sensor, scene and `binary_sensor` mapping; every `binary_sensor` phrasing both ways and the fallback, written out rather than read from the table; every category reachable from a `device_class` and back; `unknown` and `unavailable` contacts going unavailable with their last word; categories surviving a resubscription and a removal; a malformed diff refused.
- `slate_ha_actions.c`: request validation per provider, domain, action and value range; the `call_service` frame for every mapped action (`set_power` only with `false`); `set_position` refused; the failure taxonomy including the read-only `Unauthorized`; correlation by generation, expiry and the 256-entry bound.

Not covered by any test: the live connection (authentication, redirect refusal, reconnect and backoff timing against a real Home Assistant, Wi-Fi events), the HTTP handlers of all six routes, the catalog relay's state machine (single slot, 30 s expiry, stale responses), mDNS discovery, the 512 KB limit, and the editor's catalog client in `api.ts` (polling, stage fallback, cache). The firmware and editor availability rules are each tested on their own side; nothing checks that they agree.

## See also

- [home-assistant-user.md](home-assistant-user.md)
- [DESIGN.md §5.5–§5.8](../DESIGN.md#55-home-assistant-connection) and [§12](../DESIGN.md#12-security): why it works this way.
- [API.md: Home Assistant](../API.md#home-assistant): the routes.
- [CONFIGURATION.md: Which Home Assistant entities can be bound](../CONFIGURATION.md#which-home-assistant-entities-can-be-bound): domains, phrasings and icons.
- [providers-technical.md](providers-technical.md): the state store and action bus this adapter feeds.
- [editor-technical.md](editor-technical.md): the Integrations dialog and the resource picker.
- [docs/spikes/s4.md](../spikes/s4.md): the registry permission measurements behind the picker.
