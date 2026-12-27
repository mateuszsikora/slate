# External API (`direct`): technical

How `firmware/components/slate_direct` implements the `direct` provider and how the reference client in `tools/direct/` is built. The wire format (the publish request, its refusals, the `provider_attach`, `action` and `action_result` frames, the keys) is specified in [API.md](../API.md#the-direct-provider) and is not repeated here. The reasoning is in [DESIGN.md §5.4](../DESIGN.md#54-external-api-direct-provider), with [§5.3](../DESIGN.md#53-actions-and-optimistic-state) for optimistic actions and [ADR-3](../decisions/architecture.md#adr-3-integrations-are-providers-behind-a-neutral-core) for why a second provider exists at all. What a user sees is in [direct-user.md](direct-user.md).

`slate_direct` is a thin adapter. It owns publication parsing, the provider's lifecycle status and the translation of a bus request into an `action` frame. It does not own the action bus: the optimistic state, the pending marker, the 3 s deadline and the late and duplicate handling belong to `slate_action` ([providers-technical.md](providers-technical.md)). It keeps no state of its own beyond four flags: `s_network_up`, `s_consumer_attached`, `s_initialized` and `s_started`. The values live in `slate_state`.

## Data flow

### Start-up

`app_main()` in `firmware/main/main.c` initialises `slate_state` and `slate_action`, then calls `start_api()`. That function brings up `slate_api` and `slate_ws`, then calls `slate_direct_init()` before the Home Assistant, Shelly, Tuya and Onkyo providers register. `start_network()` runs next and calls `slate_direct_start()` once `slate_wifi_init()` has succeeded. A failure in either call is logged and boot continues.

`slate_direct_init()`:

1. creates `s_status_lock`, a static mutex;
2. registers provider `"direct"` with the state store (`slate_state_provider_register`) with no `subscribe` callback, because publishers push and the store refuses unbound ids on arrival. This step comes first and stands alone, so a binding to `direct` still resolves when a later step fails. If it fails, nothing else is registered;
3. sets the provider to `SLATE_PROVIDER_DEGRADED`;
4. registers `bus_dispatch` with the action bus (`slate_action_provider_register`);
5. registers `consumer_changed` (as `on_attach`) and `action_result` (as `on_result`) with the WebSocket server (`slate_ws_provider_register`);
6. registers `POST /api/v1/direct/state` with `state_handler` through `slate_api_register_uri` under `SLATE_API_AUTH_DEVICE_OR_INTEGRATION`. `slate_api` accepts that policy only for this one route, and it lets either the device session credential or a named External API key through.

Steps 4 to 6 are attempted even when an earlier one fails. The function returns the first error among the action bus, the WebSocket and the route, in that order.

`slate_direct_start()` registers `wifi_event` for every `SLATE_WIFI_EVENT`. Then, holding the lock, it reads `slate_wifi_status()` into `s_network_up` and recomputes the status. Before it runs, `s_network_up` is `true`, so a publish-only panel reports `degraded`.

### Publication

`state_handler` runs on the HTTP server task after `slate_api` has checked the bearer token:

1. `read_body` reads the whole body into a 768-byte stack buffer (`BODY_MAX`). It refuses a zero `content_len` as `empty_body`, a `content_len` of 768 or more as `too_large`, and a receive that ends early as `truncated`. It reads through `slate_api_recv_body()`, which gives the whole body 5 s, [its time limit](../API.md#refusing-a-request-that-has-a-body), and restores the socket's receive timeout afterwards.
2. `cJSON_Parse` must yield an object, otherwise the request fails with `invalid_json`.
3. `parse_snapshot` fills a `slate_snapshot_t`, and any failure becomes `400 invalid_state`. A `provider` field in the body is never read: the provider id passed on is always `SLATE_DIRECT_PROVIDER_ID`. The parser's tolerances:
   - A string or number field set to `null` counts as absent.
   - Numbers are rounded to whole numbers and must fit `int16_t` above `SLATE_STATE_ABSENT`. The semantic ranges (percentages, kelvin) are left to `slate_state_publish`.
   - A light's `power` must be `"on"` or `"off"`.
   - A cover's `motion` may be absent, which means `idle`, or `opening` or `closing`; any other value is refused.
   - A sensor's `value` is a number or a string. A string is truncated to the store's buffer. A `measurement` or `category` this firmware does not know is dropped (`SLATE_MEASUREMENT_NONE`, `SLATE_CATEGORY_NONE`), not refused.
   - In `capabilities`, unknown action names are skipped. A known one must be a boolean or an object, and an object counts as advertised. An unstated `min` or `max` becomes 0, and the store then settles what an unstated range means. A range on an action that takes no value is ignored.
4. The resource id is copied into a local buffer and `slate_state_publish("direct", &snapshot)` is called. The cJSON tree is freed before the response is built.
5. The store's return value is mapped to the response: `ESP_ERR_NOT_FOUND` is `404 resource_not_bound`, `ESP_ERR_INVALID_STATE` is `409 kind_mismatch`, `ESP_ERR_INVALID_ARG` is `400 invalid_state`, and any other error is `500 out_of_memory`. On `ESP_OK` the handler answers `202` with the accepted id.

The store makes these decisions for every provider, so this route forms no opinion of its own. The store checks the snapshot's validity before it looks up the binding, so a malformed snapshot for an unbound id is `400`, not `404`. A refused snapshot leaves the stored value as it was. A `kind_mismatch` also marks the entry, so a binding that has never had a value presents `SLATE_PRESENT_INCOMPATIBLE`. A successful publish runs the store's publish observer, which is how `slate_action` confirms or supersedes a pending action on that resource.

Nothing expires. The handler stamps no deadline, and `slate_direct` runs no timer outside the self-test, so a value stays `SLATE_PRESENT_OK` until another snapshot replaces it, the provider goes `offline`, or the binding is removed. The store is in RAM only, so a restart empties it. A configuration rebuild keeps the values of the bindings that survive it.

### Status

`update_provider_status_locked()` is the provider's only status rule. It runs with `s_status_lock` held:

| `s_network_up` | `s_consumer_attached` | Status |
|---|---|---|
| false | any | `SLATE_PROVIDER_OFFLINE` |
| true | true | `SLATE_PROVIDER_ONLINE` |
| true | false | `SLATE_PROVIDER_DEGRADED` |

`degraded` counts as serving in `slate_state`, so the resources of a publish-only feeder stay fresh. `offline` does not count as serving, so every `direct` resource with a value presents `SLATE_PRESENT_STALE`, and only `direct` resources do ([DESIGN.md §5.2](../DESIGN.md#52-normalized-resources-and-state)).

The status changes in two places:

- **`consumer_changed(ctx, attached)`**, called by `slate_ws`. It runs with `true` when a client's `provider_attach` succeeds, and with `false` when the attached client's session is released. On release it also calls `slate_action_provider_unavailable("direct", "consumer_disconnected")`.
- **`network_changed(connected)`**, called from `wifi_event` on `SLATE_WIFI_EVENT_CONNECTED` and `SLATE_WIFI_EVENT_DISCONNECTED`. On a disconnect it clears `s_consumer_attached` and calls `slate_action_provider_unavailable("direct", "network_offline")`. It does not wait for the WebSocket close, so pending actions revert at the first sign of the loss. On a reconnect the status becomes `degraded`, not `online`: an attachment counts only once a new `provider_attach` reaches `consumer_changed(true)`.

### Actions

1. A tile calls `slate_action_dispatch()`. The bus refuses a resource without a confirmed value or without the capability, applies the optimistic state, records the request as pending with a 3 s deadline, and calls this provider's `bus_dispatch`.
2. `bus_dispatch` copies the `slate_action_request_t` into a `slate_direct_action_t` and calls `slate_direct_dispatch(id, &action)`.
3. `slate_direct_dispatch` validates the request, builds the `action` frame with cJSON (the resource id is opaque and may contain characters that need escaping), and prints it unformatted. Then, holding `s_status_lock`, it calls `slate_ws_provider_send("direct", text, len)`, but only when both `s_network_up` and `s_consumer_attached` are true. Otherwise the result is `ESP_ERR_INVALID_STATE`.
4. `slate_ws_provider_send` copies the frame into the provider's queue: `SLATE_WS_ACTION_QUEUE` (4) slots of at most `SLATE_WS_ACTION_BYTES` (288) bytes. The WebSocket dispatcher sends a queued action ahead of the log backlog and the `status` heartbeat.
5. A non-`ESP_OK` return goes back through `bus_dispatch` to `slate_action_dispatch`, which moves the action straight to its error phase instead of waiting out the deadline. With no consumer attached, an action therefore fails at once ([DESIGN.md §5.4](../DESIGN.md#54-external-api-direct-provider)).

`slate_direct` does not allocate action ids and does not remember them. The id is the bus's, and the frame echoes it.

### Results

`slate_ws` accepts `action_result` only from the client that holds the attachment, and only with a numeric `id` from 0 to `UINT32_MAX` and a boolean `success`. A result from any other client, or a malformed one, is dropped without an answer. It then calls `action_result(ctx, id, success, error)`, which logs and forwards to `slate_action_result("direct", id, success, error)`:

- `success: false` moves the pending action to its error phase.
- `success: true` changes nothing for `light` and `cover`, because only a published snapshot confirms, unless the last published state already holds what the action asks for (`stop` on an `idle` cover, `set_power` to the published power); then the result confirms it ([providers-technical.md](providers-technical.md)). A `scene`'s `activate` is the other exception: the result itself completes it.
- A late or duplicate result is ignored by the bus.

## Interfaces

### Public functions (`include/slate_direct.h`)

| Symbol | Contract |
|---|---|
| `esp_err_t slate_direct_init(void)` | Registers the provider, its action adapter, its WebSocket consumer role and its route. Call after `slate_state_init()`, `slate_api_init()` and `slate_ws_init()`. `ESP_ERR_INVALID_STATE` if called twice, `ESP_ERR_NO_MEM` if the mutex cannot be created, otherwise the first registration error. |
| `esp_err_t slate_direct_start(void)` | Attaches to the Wi-Fi lifecycle. Call after `slate_wifi_init()`. `ESP_ERR_INVALID_STATE` before init or on a second call. Otherwise the result of `esp_event_handler_instance_register`. |
| `esp_err_t slate_direct_dispatch(uint32_t id, const slate_direct_action_t *action)` | Sends one action to the attached consumer, and is safe from any task. Returns `ESP_ERR_INVALID_ARG` for a NULL or empty resource, an out-of-range `action` or an unknown `value_type`. `ESP_ERR_INVALID_STATE` before init, with no consumer, or with the station down. `ESP_ERR_NO_MEM` when the frame cannot be built or the consumer's queue is full. `ESP_ERR_INVALID_SIZE` when the frame exceeds the transport's limit. Delivery is reported by the return value, never by the result callback. |
| `slate_direct_action_t` | `resource`, `action` (`slate_action_t`), `value_type` (`SLATE_ACTION_VALUE_NONE`, `_BOOL` or `_NUMBER`) and a `value` union of `bool boolean` or `int32_t number`. In the frame, `params` is `{}`, `{"value": true}` or `{"value": n}`. |
| `esp_err_t slate_direct_selftest(void)` | Present only with `SLATE_DIRECT_SELFTEST`. See [Tests](#tests). |

### Callbacks it registers

| Registered with | Callback | Called on |
|---|---|---|
| `slate_action_provider_register` | `bus_dispatch` | the task that called `slate_action_dispatch`, which for a tap is the UI task |
| `slate_ws_provider_register` | `consumer_changed`, `action_result` | the HTTP server task, inside the frame that caused them |
| `esp_event_handler_instance_register(SLATE_WIFI_EVENT, …)` | `wifi_event` | the default event loop |
| `slate_api_register_uri` | `state_handler` | the HTTP server task |

All status reads and writes, and the send decision in `slate_direct_dispatch`, happen under `s_status_lock`. As a result, an attach that races a station loss cannot leave the status `online`, and an action cannot be queued after the network has been reported down.

### Reference client (`tools/direct/`)

Both tools use only what a fresh machine has: `publish.sh` needs bash and `curl`, and `agent.py` needs the Python 3 standard library (3.9 or later, for `str.removeprefix`).

`publish.sh <host> [snapshot.json|-]` turns `host` into a base URL (it adds `http://` unless the host starts with `http://` or `https://`). It reads the body from the file, from standard input for `-`, or from the built-in `EXAMPLE` light. It sends the `Authorization` header through `curl --config -`, so the key stays out of `argv`, and `curl` runs with `--connect-timeout 5 --max-time 15`. The script prints `HTTP <code> <body>` and exits with 0 only for 202. It runs under `set -euo pipefail`, so a transport failure exits with `curl`'s status and prints nothing.

`agent.py <host> [--kind light|cover] [--resource ID] [--fail]` has these parts:

- `WebSocket`: the client side of RFC 6455 for single text frames. It sends a random key on upgrade, requires `101`, masks every frame it sends and refuses a masked server frame. It sends frames of up to 65535 bytes, sends a control ping with `ping()` and answers the panel's with a pong. Connecting times out after 10 s. `wait(seconds)` reports whether a frame has started arriving, with `select()`; once one has, each read inside it times out after 30 s.
- `Light` and `Cover`: in-memory models with `apply(action, params) -> bool` and `snapshot() -> dict`. `Light` starts on, at brightness 62 and 3200 K, and validates `set_power` (bool), `set_brightness` (0–100, where 0 switches it off) and `set_color_temperature` (2200–6500). `Cover` starts at position 43 and `idle` and refuses any non-empty `params`. Its `toggle` stops a moving cover; on an idle one it starts `closing` above position 0 and `opening` at 0. It never changes `position`. `--resource` (default `living-room`) is passed to either model, so the `living-room-blind` default in `Cover`'s constructor is not used from the command line.
- `publish(base, token, snapshot)`: the HTTP publication, with `urllib`.
- `publish(base, token, snapshot)` prints and survives a refusal (`HTTPError`) and a failure to reach the panel (`URLError`, `OSError`).
- `serve()`: one session. It opens `/api/v1/ws` and sends `auth`. On `auth_ok` it sends `provider_attach` for `direct` followed by a control ping. The panel's HTTP server answers a control ping itself (`slate_ws` does not set `handle_ws_control_frames`) and handles one session's frames in order, so a `provider_busy` would arrive before the pong; on that first pong `serve()` publishes the model's snapshot, because the bus refuses a tap on a resource with no confirmed value. Then it loops: after `KEEPALIVE_S` (20 s) with nothing arriving it sends a control ping, and a ping unanswered for `PONG_TIMEOUT_S` (10 s) raises `ConnectionError`, because a send into a connection nobody is at the end of succeeds for minutes. The deadline is checked at the top of every pass, so a stream of other frames does not stretch it, but only when nothing is waiting to be read, so a pong that arrived while the agent was busy still counts; a frame that stops arriving halfway is bounded instead by the 30 s read timeout. A first snapshot that does not reach the panel (`publish()` returns `False`; a refusal returns `True`) is published again after `PUBLISH_RETRY_S` (2 s), doubling up to `KEEPALIVE_S`, until one arrives, because the tile refuses taps until it has a state and no action would come to publish it; an `action` is applied, answered with `action_result` (with `error: "unsupported_action"` when `apply` refuses, and `"refused_by_agent"` under `--fail`), and, when applied, followed by `publish()` of the model's snapshot. `status` and `log` frames are printed; these arrive only with a device session credential, because `slate_ws` sends them to no External API session. A close frame or an `OSError` after `auth_ok` ends the session normally; one before it is raised. `auth_invalid` raises `Fatal` and `provider_busy` raises `Busy`.
- `main()`: reads the key from `SLATE_API_KEY` or `SLATE_TOKEN`, strips any scheme from `host` and splits off the port (default 80), and calls `serve()` in a loop. A session that ends is followed by a reconnect after a pause that starts at 1 s and doubles after every attempt up to `RECONNECT_MAX_S` (30 s); only a session that lasted `STEADY_SESSION_S` (30 s) starts it at 1 s again, so a panel that accepts and closes at once is not reconnected to every second. An `OSError` or `Busy` before the panel has ever accepted the agent, and any `Fatal`, ends the run with 1. A `Busy` after that is waited out like a drop: it is usually the agent's own previous session, which the panel releases once TCP keep-alive (`slate_api.c`: 10 s idle, then 3 probes 5 s apart) declares it dead. Refusals that go on for `BUSY_GIVE_UP_S` (60 s) without an accepted session in between end the run with 1, because then another client holds the attachment. Ctrl-C ends the run with 0.

## Configuration

`slate_direct` has no Kconfig options and no settings. These are what governs it:

| Name | Value | Where | Effect |
|---|---|---|---|
| `SLATE_DIRECT_PROVIDER_ID` | `"direct"` | `slate_direct.c` | the provider id in the store, on the bus, on the WebSocket and in every frame |
| `BODY_MAX` | 768 | `slate_direct.c` | stack buffer for the publish body. A body must be under 768 bytes. |
| `SLATE_WS_MAX_PROVIDERS` | 1 | `slate_ws.c` | WebSocket consumer roles. `direct` is the only one. |
| `SLATE_WS_ACTION_QUEUE`, `SLATE_WS_ACTION_BYTES` | 4, 288 | `slate_ws.c` | the consumer's action queue, and the frame ceiling behind `ESP_ERR_INVALID_SIZE` |
| `ACTION_TIMEOUT_US`, `ERROR_VISIBLE_US` | 3 s, 1.5 s | `slate_action.c` | the confirmation deadline, and how long the error feedback shows |
| `SLATE_DIRECT_SELFTEST` | unset | CMake (`-DSLATE_DIRECT_SELFTEST=1`) | compiles `slate_direct_selftest()` into the image and has `main.c` call it after init |
| `SLATE_API_KEY` | unset | environment of `publish.sh` and `agent.py` | the bearer credential |
| `SLATE_TOKEN` | unset | environment of `publish.sh` and `agent.py` | fallback used when `SLATE_API_KEY` is empty, normally a device session credential |

The External API keys themselves (four at most, stored as SHA-256 digests) belong to `slate_store` and `slate_integrations`; see [API.md](../API.md#external-api-keys).

## Failure modes

### HTTP, from `POST /api/v1/direct/state`

| Status and code | Cause |
|---|---|
| `401 unauthorized` | no bearer header, or one that matches neither the device credential nor an External API key (`slate_api`) |
| `400 empty_body` | `content_len` is 0 |
| `413 too_large` | `content_len` is 768 or more |
| `400 truncated` | `slate_api_recv_body()` failed: the connection ended, or the declared length had not arrived 5 s after reading started |
| `400 invalid_json` | the body is not a JSON object |
| `400 invalid_state` | `parse_snapshot` failed, or `slate_state_publish` returned `ESP_ERR_INVALID_ARG` (an out-of-range value, an empty sensor text, a non-finite number, a range that cannot be drawn, a resource id longer than 63) |
| `404 resource_not_bound` | the active configuration does not bind `direct` to that id |
| `409 kind_mismatch` | the binding's kind differs from the snapshot's |
| `500 out_of_memory` | any other store error, or the response could not be built |

### WebSocket

From `slate_ws`, in answer to `provider_attach`: `provider_busy` when another session holds the attachment, `provider_required` when `provider` is not a string, `provider_not_found` for an id with no consumer role, and `scope_forbidden` when an External API session names a provider other than `direct`. A repeated `provider_attach` from the session that already holds the attachment gets no answer and does not call `consumer_changed`. Revoking any External API key (`slate_ws_external_keys_changed`) closes every External API session, and the release reaches `consumer_changed(false)`.

### What the panel shows

A tile fed by `direct` presents according to `slate_state`'s presentation rules and `slate_action`'s feedback. The user-visible results are in [direct-user.md](direct-user.md#what-the-panel-shows). The ones specific to this provider:

- **Feeder stopped, still on the network:** values stay `SLATE_PRESENT_OK` with no limit, because nothing expires them. A feeder that wants a tile to look stale has to publish `available: false`.
- **No consumer:** `degraded`. The status bar's provider summary reads `DIRECT DEGRADED` when no bound provider is in a worse state, and every tap fails synchronously.
- **Station down:** `offline`. The summary reads `DIRECT OFFLINE`, `direct` resources are `SLATE_PRESENT_STALE`, and pending actions fail.
- **Consumer during a station drop:** the session does not outlive the drop. ESP-IDF's default station handler runs `esp_netif_down()` on `WIFI_EVENT_STA_DISCONNECTED` (`wifi_default.c`), which sets the station's address to `0.0.0.0` whether it came from DHCP or is static, and lwIP aborts every TCP connection on the old address. `slate_ws` sees the socket fail, the teardown releases the attachment and calls `consumer_changed(false)`, and the client's next session attaches without `provider_busy`. On a panel this takes a few milliseconds after `network: down`, with `httpd_ws: … Failed to read header byte (socket FD invalid)` or `httpd_sock_err: error in recv : 113` (`ECONNABORTED`) in the log. The client is not told, because nothing can leave a station that is down; it finds out when it next sends, which is what `agent.py`'s control ping is for.

### Log (tag `direct`)

Publication refused by the store, one line per request:

- `W direct: <id> is not bound by the active configuration`
- `W direct: <id> was published as a different kind than its binding`

Actions:

- `W direct: action <n> on <resource> not delivered: ESP_ERR_INVALID_STATE` when no consumer is attached or the station is down; `ESP_ERR_NO_MEM` when the consumer's queue is full or the frame could not be built; `ESP_ERR_INVALID_SIZE` when the frame exceeds the transport's limit.
- `W direct: action <n> failed: <error>` when the consumer answered `success: false`, with `no reason given` when it sent no `error`. `slate_action` logs the same result again as `W slate_action: direct action <n> failed: <error>`.
- From `slate_action`, when no confirming snapshot arrives: `W slate_action: action <n> on direct:<resource> timed out`. When the consumer detaches or the station drops with actions pending: `W slate_action: provider direct unavailable: consumer_disconnected` or `… network_offline`.
- From `slate_ws`, when a second client tries to attach: `W ws: provider direct already has an action consumer`. The `I` lines `provider direct gained an action consumer` and `provider direct lost its action consumer` mark attach and release.

Start-up, each followed by a degraded but running panel:

- `E direct: semantic action dispatch unavailable: <err>`: the action bus refused the registration, so taps on `direct` tiles cannot be routed.
- `E direct: action consumers cannot attach: <err>`: the WebSocket server refused the role, for example because `SLATE_WS_MAX_PROVIDERS` is exhausted.
- `E direct: state publication unavailable: <err>`: the route could not be registered, for example because the HTTP server has no free handler slots. Bindings still resolve, and tiles show the missing placeholder.
- `E slate: direct provider degraded: <err> — continuing` follows any of the three, or a store registration failure.
- `E slate: direct provider network lifecycle unavailable: <err> — continuing`: `slate_direct_start()` failed. The status then never reaches `offline`, and Wi-Fi loss does not stale `direct` tiles.

A healthy boot logs `I direct: provider ready: POST /api/v1/direct/state`.

### Reference client

- `publish.sh`: `set SLATE_API_KEY to a named External API key` (exit 2), the usage text (exit 2), `no snapshot at <path>` (exit 1), `HTTP <code> <body>` (exit 1 unless 202), and `curl`'s own exit status with no output when the panel cannot be reached.
- `agent.py`: `set SLATE_API_KEY to a named External API key` (exit 2). `the panel rejected the token` on `auth_invalid` (exit 1). `panel refused: provider_busy (another client is attached)` (exit 1 on the first connection, otherwise followed by `reconnecting in <n> s`, or by `still refused after 60 s: another client holds the attachment` and exit 1 once the refusals have lasted 60 s); `panel refused: <code>` on any other `error` frame, after which it keeps running. `cannot reach <host>: <reason>` when connecting or upgrading fails (exit 1 before the first accepted session, otherwise followed by `reconnecting in <n> s`). `connection lost: <reason>` when an accepted session ends, for example `panel closed the connection (<code>)`, `the panel closed the connection`, `the panel did not answer a ping within 10 s` or `the panel sent a masked frame`, followed by `reconnecting in <n> s`. `  publish refused: HTTP <code> <body>` and `  publish failed: <reason>` when a publication is refused or does not arrive, after which it keeps running. Problems go to standard error and everything else to standard output. A frame that is not JSON still ends it with a traceback.

## Tests

- **Host:** `tools/direct/test_agent.py` covers the `Cover` model of `agent.py` (`toggle` starts motion from an idle cover in the right direction for positions 0 and 43, and stops motion in either direction) and runs `serve()` and `main()` against `FakePanel`, a loopback WebSocket and `POST /api/v1/direct/state` that answers control pings as the panel does. Those cases check that the first publication waits for the attach to be taken and is published again until it arrives, that a `provider_busy` publishes nothing, that `auth_invalid` is fatal, that silence is pinged and an unanswered ping ends the session, that nothing listening exits 1 without a traceback, that `provider_busy` on the first connection exits 1, after a drop is retried, and exits 1 once it outlasts `BUSY_GIVE_UP_S`, and that short sessions keep the pause doubling. The suite runs with the command in [the testing guide](../guides/testing.md#python-tests) and is not run in CI. Nothing on the host tests `Light`, a real panel or `publish.sh`.
- **Firmware:** the `SLATE_DIRECT_SELFTEST` block in `slate_direct.c` defines `slate_direct_selftest()`, which `main.c` calls after `slate_direct_init()`. Its checks cover:
  - the provider registering as `degraded`;
  - binding a fixture;
  - attachment making it `online`;
  - station loss making it `offline` and its resources stale;
  - recovery making it `degraded`, with the stale consumer dropped and the resources fresh again;
  - a bus action with no consumer failing immediately with `ESP_ERR_INVALID_STATE`;
  - `slate_direct_dispatch` refusing an empty resource and an invalid value type;
  - the demonstration timer being created.

  The self-test binds a fixture, `living-room` as a published light and `hall-temperature` as an unpublished sensor, and arms one `set_power` `false` action on `living-room` that every later consumer attach schedules 2 s afterwards. The fixture does not outlive boot: `app_main` starts the UI right after the API, and `slate_ui_init()` replaces the whole binding set with the stored configuration's, or clears it when there is none. To exercise `agent.py` or `publish.sh`, bind the resources through a published dashboard. CI compiles this self-test in the development variant's "Compile hardware self-tests" step (`.github/workflows/ci.yml`), but does not run it. How to build and run one is in [the testing guide](../guides/testing.md#firmware-self-tests).
- **Elsewhere:** the store's three refusals, the presentation rules and invariant 4 are exercised by the `slate_state` self-test against fixture providers. The bus behaviour that `direct` relies on is enforced by `slate_action`'s self-test against a fixture adapter: [invariant 1](../invariants.md) (a refused capability never reaches the adapter), [invariant 2](../invariants.md) (a provider disconnect reverts pending actions at once, which `consumer_changed` and `network_changed` trigger through `slate_action_provider_unavailable`) and [invariant 3](../invariants.md) (late and duplicate results change nothing). The one-entry-per-pair rule of [invariant 4](../invariants.md) is the one that bounds what a LAN publisher can allocate.
- **Not covered by any test:**
  - `state_handler`, `read_body` and `parse_snapshot`;
  - the route's authentication with an External API key;
  - `provider_attach`, `provider_busy` and `scope_forbidden`;
  - building and delivering the `action` frame, and routing `action_result`.
- **Scenario:** `test_station_drop_releases_consumer_for_a_new_session` in `firmware/tests/esp32tl/test_provider_contract.py` drops the station with a consumer attached and checks that a new session attaches and `direct` reads `online`.


## See also

- [direct-user.md](direct-user.md): what a user does and sees.
- [API.md: the direct provider](../API.md#the-direct-provider), [WebSocket](../API.md#websocket), [External API keys](../API.md#external-api-keys), [Normalized resources](../API.md#normalized-resources).
- [DESIGN.md §5.1](../DESIGN.md#51-provider-boundary), [§5.3](../DESIGN.md#53-actions-and-optimistic-state), [§5.4](../DESIGN.md#54-external-api-direct-provider), [§4.3](../DESIGN.md#43-authentication).
- [providers-technical.md](providers-technical.md): the state store and the action bus this provider plugs into.
- [editor-technical.md](editor-technical.md): the Integrations dialog that creates and revokes keys.
