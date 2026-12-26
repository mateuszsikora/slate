# Providers: technical

How a provider plugs into Slate, for whoever changes the core or adds a provider. Three components: `slate_state` is the provider-neutral state store, `slate_action` the semantic action bus, and `slate_integrations` the routes that manage External API keys, the credential scripts use to publish into the `direct` provider. Why the boundary has this shape is in [DESIGN.md §5.1](../DESIGN.md#51-provider-boundary), [§5.2](../DESIGN.md#52-normalized-resources-and-state) and [§5.3](../DESIGN.md#53-actions-and-optimistic-state), and in [ADR-3](../decisions/architecture.md#adr-3-integrations-are-providers-behind-a-neutral-core). The wire form of the normalized vocabulary is in [API.md](../API.md#normalized-resources). There is no user document for this feature: a user meets providers through each integration's own document (`home-assistant-user.md`, `direct-user.md`, `shelly-user.md`, `onkyo-user.md`, `tuya-user.md`).

`slate_state` and `slate_action` depend on nothing but `esp_timer` (and `slate_action` on `slate_state`): no HTTP server, WebSocket, cJSON or LVGL. Their `CMakeLists.txt` says so, and a `REQUIRES` line that grows a transport is the boundary being lost.

## Data flow

### Boot and registration

`app_main` in `firmware/main/main.c` calls `slate_state_init()` (creates the store's mutex, allocates no table) and then `slate_action_init()` (creates the bus mutex, starts a 100 ms periodic `esp_timer` named `slate_action`, and installs the bus as the store's publication observer). Either failing is logged and boot continues with that half degraded.

`start_api()` then calls each provider's init: `slate_direct_init()`, `slate_ha_init()`, `slate_shelly_init()`, `slate_tuya_init()`, `slate_onkyo_init()`, in that order. Each init registers the provider twice, once with `slate_state_provider_register()` (id, optional `subscribe` callback, `ctx`) and once with `slate_action_provider_register()` (id, `dispatch` callback, `ctx`). The registration order is the order of the `providers` list in `GET /status`. A provider registers at boot even with no credentials or bindings, so its bindings resolve to a provider with an honest status. Registration is permanent; there is no unregister. `start_network()`, after `slate_wifi_init()`, then calls each provider's start (`slate_direct_start()`, `slate_shelly_start()`, `slate_onkyo_start()`, `slate_tuya_start()`, `slate_ha_start()`), which creates the provider's own task, queue or connection.

A freshly registered provider has status `unconfigured`. Both tables hold at most `SLATE_STATE_MAX_PROVIDERS` (12) providers and copy the id.

### Bindings and rebuilds

The UI runtime turns the dashboard's bindings into an array of `slate_binding_t` (provider, resource, the kind the tile's component expects) and calls `slate_state_bind()` on the LVGL task when it activates a tree ([DESIGN.md §6.4](../DESIGN.md#64-ui-lifecycle); the tree side is in `dashboard-technical.md`). The binding set is the store's allocation: a resource nobody binds has no entry and nowhere to be written.

`slate_state_bind()` runs in this order:

1. **Validate everything before allocating.** Every provider id must be 1 to 15 bytes, every resource id 1 to 63 bytes, every kind one of the four. Ids are refused, never truncated. Two bindings naming the same pair with different kinds are refused. Duplicates with the same kind are collapsed, and more than `SLATE_STATE_MAX_RESOURCES` (256) distinct pairs are refused; a longer list whose duplicates collapse under the cap is accepted. Any refusal returns before anything is allocated, so the active set stays as it was ([invariant 5](../invariants.md)).
2. **Allocate one table** of exactly the distinct pairs, in PSRAM, with internal RAM as the fallback. There is one entry per provider and resource pair however many tiles bind it ([invariant 4](../invariants.md)).
3. **Fill it and carry values across.** For a pair that was bound before with the same kind, the new entry takes the old one's name, area, capabilities, state, timestamp, `available`, mismatch record and undelivered-change flag. The flag is carried because the replacement tree was drawn from values read just before the swap, and a snapshot that landed in between has to reach it. A pair whose kind changed starts empty.
4. **Swap** the tables under the lock (the fill above runs under it too), then free the old table after releasing it.
5. **Hand each provider its subset.** For every registered provider with a `subscribe` callback, the store collects that provider's resource ids and calls `subscribe(ctx, resources, count)` outside the lock, on the binding task. Every provider is called on every successful bind, including with `count == 0`, which means unsubscribe from everything. `resources` is NULL when the whole set is empty, so read `count` first. The strings belong to the store and are valid only during the call. A non-`ESP_OK` return is logged and does not fail the rebuild.
6. **Wake the UI** if a carried entry had an undelivered change.

`slate_state_bind(NULL, 0)` releases the table and unsubscribes every provider. The action bus does not observe rebuilds: an overlay for a pair a rebuild drops runs until its deadline.

### Publishing state

A provider calls `slate_state_publish(provider, snapshot)` from any task with one complete `slate_snapshot_t`. There are no diffs at this boundary; an adapter that receives diffs (Home Assistant) expands them against its own copy first. The store checks, in order:

1. The resource id is valid, the kind is one of the four, and the kind-specific state is renderable (see [Schema](#schema)). Otherwise `ESP_ERR_INVALID_ARG`.
2. The capabilities are normalized: action bits the kind cannot have are dropped, an advertised `set_brightness` or `set_position` with a zero range becomes 0 to 100, and the range of an unadvertised capability is zeroed. A range that is inverted or outside its scale is `ESP_ERR_INVALID_ARG`.
3. Under the lock, the pair must be bound (`ESP_ERR_NOT_FOUND` otherwise) and bound as the snapshot's kind. A kind mismatch records the received kind on the entry, marks it changed and returns `ESP_ERR_INVALID_STATE`; the entry's last confirmed value is kept and is still what is shown.
4. On success the entry is replaced whole: name and area are copied (truncated to 63 and 31 bytes; NULL means none), the state union is zeroed and the kind's member copied, a sensor with a `measurement` and no `category` gets the category the measurement implies, the mismatch record is cleared, and `updated_us` is set to `esp_timer_get_time()`.
5. Outside the lock, the publication observer (the action bus) sees the accepted snapshot, then the wake callback runs. Both run on the publishing task.

No refusal changes the last confirmed value. `slate_direct` maps the three refusals to `404 resource_not_bound`, `409 kind_mismatch` and `400 invalid_state` ([API.md](../API.md#the-direct-provider)).

### Provider status and presentation

A provider reports its lifecycle with `slate_state_provider_set_status()` or `slate_state_provider_set_status_reason()`. `online` and `degraded` are serving; `unconfigured`, `connecting`, `offline` and `error` are not. A reason is kept only with `error`, must be at most 31 characters of `a-z`, `0-9` and `_`, and is cleared by any other status. It appears as `reason` in the provider entries of [`GET /status`](../API.md#providers-and-get-resources). A status change that crosses the serving boundary marks that provider's entries with a value as changed and wakes the UI; other providers' entries are untouched.

Every read computes a `slate_presentation_t` for the entry, in this order:

| Presentation | When |
|---|---|
| `missing_provider` | no provider with that id is registered in the store (a configuration naming a provider this build lacks) |
| `stale` | the entry has a value and its provider is not serving |
| `ok` | the entry has a value, the provider is serving and the last snapshot said `available` |
| `unavailable` | the entry has a value, the provider is serving and the last snapshot said not `available` |
| `incompatible` | no value yet, and the last snapshot was refused for its kind; `mismatch_kind` holds the kind received |
| `missing` | no value yet |

A tile with a confirmed value keeps showing it while snapshots of the wrong kind arrive. What each presentation looks like on screen is in `dashboard-technical.md`.

### How state reaches the screen

The store notifies and never draws. `slate_ui` installs `schedule_update` as both the store's wake (`slate_state_set_wake()`) and the bus's wake (`slate_action_set_wake()`). It posts one `update_work` call to the LVGL task through `slate_display_post()`, coalesced by an atomic flag. On the LVGL task, `update_work` calls `slate_state_drain()` and then reads every bound view with `slate_state_get()` and `slate_action_feedback()`. A one-second LVGL timer does the same, as the fallback when the display queue is full.

The store coalesces rather than queues: each entry has one `changed` flag, so two snapshots between drains are delivered once, with the current value. `slate_state_drain()` visits changed entries outside the lock; its callback must not call `slate_state_bind()`. Reads always copy (`slate_state_get()`, `slate_state_at()`); nothing hands out a pointer into the table. The same copies feed `GET /resources`, `GET /status` and the WebSocket `status` frames in `slate_api` and `slate_ws`.

### Actions

A component calls `slate_action_dispatch()` with a `slate_action_request_t` (provider, resource, action, and a typed value: none, bool or int32). The bus, in order:

1. Validates the ids and the enums (`ESP_ERR_INVALID_ARG`).
2. Reads the resource from the store: unbound is `ESP_ERR_NOT_FOUND`; any presentation other than `ok` is `ESP_ERR_INVALID_STATE`, so stale, unavailable, missing and incompatible resources cannot be acted on.
3. Checks that the resource's capabilities advertise the action (`ESP_ERR_NOT_SUPPORTED`). A refused capability never reaches the adapter ([invariant 1](../invariants.md)).
4. Computes the optimistic state from the confirmed state and checks the value. `toggle`, `open`, `stop`, `close` and `activate` take no value, `set_power` a bool, the `set_*` numbers an int32 (`ESP_ERR_INVALID_ARG` otherwise). The number must lie inside the advertised range; colour temperature is checked against its range only if one was stated, and must be 1 to 32767 (`ESP_ERR_INVALID_SIZE`). `toggle` flips a light's power; on a cover it stops a moving cover, otherwise starts it closing if its position is above 0 and opening if not. `set_position` sets the position and the direction of travel.
5. Looks up the action adapter (`ESP_ERR_NOT_FOUND` if the provider registered none), drops any earlier overlay for the same pair, assigns the next correlation id (a global `uint32_t` counter that skips 0), stores the overlay as `pending` with a 3 s deadline, writes `out_id` and wakes the UI.
6. Calls the adapter's `dispatch(ctx, id, request)` outside the lock, on the caller's task (the LVGL task for a tile). A non-`ESP_OK` return is an immediate delivery failure: the overlay turns to `error` and the adapter's error is returned.

The overlay then ends in one of these ways:

| Event | Effect |
|---|---|
| an accepted snapshot for the pair from the same provider | a `pending` overlay is removed whether the snapshot matches the optimistic value or not (a `success` or `error` overlay stays until its own timer); a disagreeing real update wins at once. Scene activations ignore snapshots |
| `slate_action_result(provider, id, true, NULL)` | delivery acknowledged; a stateful action stays `pending` until a snapshot or the deadline. A scene `activate` turns `success` for 0.5 s. When a success arrives for an action still pending, `slate_action_result()` reads the current confirmed state (outside its lock, then looks the entry up again) and clears the action at once if `already_holds()` finds the state already reported, motion included: `stop` on a cover reported idle, `open` on one reported opening or idle at 100, `close` on one reported closing or idle at 0, `set_position` on one idle at that position, and `set_power`, `set_brightness` or `set_color_temperature` at the current value. A cover at 100 that is closing does not hold an `open`, although a snapshot at 100 would confirm one. Checking at the result rather than at dispatch means a publication that landed in between is taken into account. `toggle` never qualifies, and an absent value never matches one requested. Such an action leaves a provider nothing new to report, so no snapshot would confirm it |
| `slate_action_result(provider, id, false, error)` | `error` for 1.5 s, then removed |
| no snapshot within 3 s | `error` for 1.5 s, then removed |
| `slate_action_provider_unavailable(provider, error)` | every `pending` overlay of that provider turns `error` at once; other providers' overlays keep waiting ([invariant 2](../invariants.md)) |
| a new action on the same pair | the old overlay is replaced; results for the old id are ignored |

A result whose id is unknown, belongs to another provider, or whose overlay is no longer `pending` is ignored, so a late or second result changes nothing ([invariant 3](../invariants.md)). The confirmed value is never written by the bus: dropping an overlay reveals the store's value as it is. Deadlines are checked by the 100 ms timer, so a timeout lands between 3.0 and 3.1 s. Components read the overlay with `slate_action_feedback()`: `phase` (`idle`, `pending`, `success`, `error`), the correlation id, and the optimistic `slate_state_value_t` while `pending`.

### External API keys

`slate_integrations_init()` is called from `start_api()` and registers `GET`, `POST` and `DELETE` on `/api/v1/integration-keys`, each requiring the administrator credential (`SLATE_API_AUTH_DEVICE_TOKEN`). `POST` reads a body of at most 95 bytes, takes `name`, and calls `slate_store_integration_key_create()`, which generates a 32-character token and an 8-character id and persists only the token's SHA-256 digest. The handler returns the plaintext once and zeroes its copies. `DELETE ?id=` calls `slate_store_integration_key_revoke()` and then `slate_ws_external_keys_changed()`, which closes every WebSocket client authenticated with an External API key, not only the one using the revoked key. Which requests a key authorizes is `slate_api`'s and `slate_ws`'s business ([API.md](../API.md#external-api-keys)).

## Schema

These are the in-memory types a provider fills; their JSON form is in [API.md](../API.md#normalized-resources).

**`slate_snapshot_t`** (`slate_state.h`), what a provider publishes:

| Field | Type | Rule |
|---|---|---|
| `resource` | `const char *` | 1 to 63 bytes; refused, never truncated |
| `kind` | `slate_kind_t` | `light`, `cover`, `sensor`, `scene`; must equal the binding's kind |
| `name` | `const char *` | optional (NULL); truncated to 63 bytes |
| `area` | `const char *` | optional (NULL); truncated to 31 bytes |
| `available` | `bool` | false keeps the value and presents `unavailable` |
| `capabilities` | `slate_capabilities_t` | `actions` bitmask of `1u << slate_action_t`, plus min/max for brightness, colour temperature and position; all zero means read-only |
| `state` | `slate_state_value_t` | union with one member per stateful kind |

The provider id is not a field: it is the first argument of `slate_state_publish()`. Strings are copied, so the caller's buffers are free on return.

**State and capabilities by kind:**

| Kind | State (`slate_state_value_t` member) | Valid when | Actions the store keeps |
|---|---|---|---|
| `light` | `light.on`, `light.brightness` (per cent), `light.color_temperature` (kelvin) | brightness is `SLATE_STATE_ABSENT` or 0 to 100; colour temperature is `SLATE_STATE_ABSENT` or above 0 | `toggle`, `set_power`, `set_brightness`, `set_color_temperature` |
| `cover` | `cover.position` (per cent open), `cover.motion` (`idle`, `opening`, `closing`) | position is `SLATE_STATE_ABSENT` or 0 to 100 | `toggle`, `open`, `stop`, `close`, `set_position` |
| `sensor` | `sensor.numeric`, `sensor.value` (double), `sensor.text` (31 bytes), `sensor.unit` (15 bytes), `sensor.measurement`, `sensor.category` | numeric values are finite; textual values are non-empty and fit; `measurement` and `category` are in their enums | none |
| `scene` | none | always | `activate` |

`SLATE_STATE_ABSENT` (`INT16_MIN`) marks an optional number the resource did not report. Capability ranges: brightness and position need `0 <= min <= max <= 100` when advertised; a stated colour-temperature range needs `0 < min <= max`, and an all-zero one means unstated. The measurement and category vocabularies are `slate_measurement_t` and `slate_category_t`, spelled as in [API.md](../API.md#normalized-resources).

**`slate_resource_t`**, what a reader gets: the binding's provider, resource and kind; `mismatch_kind`; `presentation`; name; area; normalized capabilities; state; and `updated_us` (`esp_timer` time of the last accepted snapshot, 0 for never). `state` and `capabilities` mean something only when `updated_us` is non-zero.

**`slate_action_request_t`** (`slate_action.h`): `provider`, `resource`, `action`, `value_type` (`SLATE_ACTION_VALUE_NONE`, `_BOOL`, `_NUMBER`) and the `value` union (`boolean`, `number` as `int32_t`).

## Interfaces

### Adding a provider

A new provider is a component under `firmware/components/` with an init and a start function, wired into `firmware/main/main.c` like the existing five: init in `start_api()`, start in `start_network()`, and the component added to `REQUIRES` in `firmware/main/CMakeLists.txt`. It implements:

1. **An id** of at most 15 bytes, stored in configurations and shown in `GET /status`.
2. **Registration** in its init, after `slate_state_init()` and `slate_action_init()`: `slate_state_provider_register()` with a `subscribe` callback (or NULL if it has nothing to do with the binding set), and `slate_action_provider_register()` with a `dispatch` callback if any of its resources advertise actions. Without the action registration, every action on its resources returns `ESP_ERR_NOT_FOUND`.
3. **`subscribe(ctx, resources, count)`**: copy the ids it needs, start or stop watching them, return quickly. It runs on the LVGL task and may call back into the store (to publish a cached value, for example). Report trouble through status rather than the return value.
4. **Status**: move from `unconfigured` through `connecting` to `online`, `degraded`, `offline` or `error`, with a reason for `error` that the API can show.
5. **Snapshots**: publish complete snapshots for bound resources from its own task, with `available` false when the device is unreachable. The store carries `available` and the value across a rebuild, so a provider that loses a device must publish `available: false` rather than rely on the rebuild to clear it.
6. **`dispatch(ctx, id, request)`**: translate the semantic action into its own transport without blocking (the shipped adapters enqueue to their task), return an error if it cannot take the request, otherwise `ESP_OK` and later `slate_action_result(provider, id, success, error)`. Success means only that the device accepted the request; the state change must arrive as a snapshot.
7. **Disconnects**: call `slate_action_provider_unavailable(provider, error)` when its transport goes away, so pending actions fail at once instead of after 3 s.

In return the core guarantees:

- Only resources the active dashboard binds reach `subscribe`, and only those can be published; anything else is refused with `ESP_ERR_NOT_FOUND`.
- `dispatch` only sees actions on a resource that is bound, `ok` (provider serving, resource available, kind matching), advertises the action, and carries a value of the right type inside the advertised range ([invariant 1](../invariants.md)).
- Capabilities a kind cannot have are dropped and unstated percentage ranges become 0 to 100 before anyone reads them.
- The provider's own `offline` or `error` stales only its own tiles.
- Late and duplicate results are harmless ([invariant 3](../invariants.md)); a disconnect fails only its own pending actions ([invariant 2](../invariants.md)).
- Neither lock is held while a provider's callback runs.

### Functions

| Function | Caller | Notes |
|---|---|---|
| `slate_state_init()` | `app_main` | idempotent |
| `slate_state_provider_register(const slate_state_provider_t *)` | provider init | `ESP_ERR_INVALID_ARG` bad id (checked first, so it is returned even before `slate_state_init()`), `ESP_ERR_INVALID_STATE` store not initialized or duplicate id, `ESP_ERR_NO_MEM` table full |
| `slate_state_provider_set_status(id, status)`, `slate_state_provider_set_status_reason(id, status, reason)` | provider, any task | `ESP_ERR_NOT_FOUND` for an unregistered id; `ESP_ERR_INVALID_ARG` for a bad status or reason |
| `slate_state_provider_status(id)`, `slate_state_provider_count()`, `slate_state_provider_at(i, out)` | `slate_api`, `slate_ws` | `resource_count` counts bound entries of that provider |
| `slate_state_bind(bindings, count)` | `slate_ui`, LVGL task only | see [Bindings and rebuilds](#bindings-and-rebuilds) |
| `slate_state_count()` | `slate_api` | distinct bound pairs |
| `slate_state_publish(provider, snapshot)` | provider, any task | see [Publishing state](#publishing-state) |
| `slate_state_set_publish_observer(fn, ctx)` | `slate_action_init()` | one observer; runs on the publishing task after the lock is released |
| `slate_state_get(provider, resource, out)`, `slate_state_at(i, out)` | any reader | copies; `ESP_ERR_NOT_FOUND` if unbound or past the end |
| `slate_state_set_wake(fn, ctx)`, `slate_state_drain(fn, ctx)` | `slate_ui` | the wake must not block or call into the store |
| `slate_kind_str`, `slate_action_str`, `slate_provider_status_str`, `slate_measurement_str`, `slate_category_str`, `slate_presentation_str` and the `_from_str` parsers | API, config parser, logs | the spellings of the vocabulary |
| `slate_action_init()` | `app_main` | idempotent |
| `slate_action_provider_register(const slate_action_provider_t *)` | provider init | `dispatch` is required; same errors as the store's registration |
| `slate_action_dispatch(request, out_id)` | components | see [Actions](#actions) |
| `slate_action_result(provider, id, success, error)` | provider, any task | ignored unless the id is the provider's and still `pending` |
| `slate_action_provider_unavailable(provider, error)` | provider, any task | fails that provider's pending actions |
| `slate_action_feedback(provider, resource, out)` | `slate_ui` | `idle` when there is no overlay |
| `slate_action_set_wake(fn, ctx)` | `slate_ui` | |
| `slate_integrations_init()` | `start_api()` | registers the three key routes |

Before `slate_state_init()` or `slate_action_init()` has succeeded, every function of that component that returns an error returns `ESP_ERR_INVALID_STATE`, and the others do nothing.

## Configuration

There are no Kconfig options or settings. The limits are compile-time constants:

| Constant | Value | Where |
|---|---|---|
| `SLATE_STATE_MAX_PROVIDERS` | 12 | `slate_state.h`; both registration tables |
| `SLATE_STATE_MAX_RESOURCES` | 256 distinct pairs | `slate_state.h` |
| `SLATE_PROVIDER_ID_MAX`, `SLATE_RESOURCE_ID_MAX` | 15, 63 bytes | `slate_state.h`; identity, refused when longer |
| `SLATE_RESOURCE_NAME_MAX`, `SLATE_RESOURCE_AREA_MAX` | 63, 31 bytes | `slate_state.h`; truncated |
| `SLATE_SENSOR_TEXT_MAX`, `SLATE_SENSOR_UNIT_MAX` | 31, 15 bytes | `slate_state.h` |
| `SLATE_PROVIDER_REASON_MAX` | 31 bytes | `slate_state.h` |
| `ACTION_TIMEOUT_US` | 3 s | `slate_action.c`; wait for a confirming snapshot |
| `ERROR_VISIBLE_US`, `SUCCESS_VISIBLE_US` | 1.5 s, 0.5 s | `slate_action.c`; how long `error` and `success` last |
| `TIMER_PERIOD_US` | 100 ms | `slate_action.c`; deadline check period |
| `SLATE_INTEGRATION_KEY_MAX` | 4 keys | `slate_store.h` |

The build flags `SLATE_STATE_SELFTEST` and `SLATE_ACTION_SELFTEST` compile in the self-tests (see [Tests](#tests)).

## Failure modes

**What a user can see.** On screen, the presentations of [Provider status and presentation](#provider-status-and-presentation) and the action phases, drawn by `slate_ui` (text in `dashboard-technical.md`). Through the API, provider `status` and `reason` in `GET /status`, and the publish refusals `slate_direct` maps (`direct-technical.md`). The key routes in `slate_integrations` return these codes:

| Status and code | Route | Cause |
|---|---|---|
| `400 invalid_json` | `POST` | empty body, or the body could not be read: the connection ended, or the body had not all arrived 5 s after reading started (`slate_api_recv_body()`) |
| `413 too_large` | `POST` | body of 96 bytes or more |
| `400 name_required` | `POST` | body is not a JSON object with a string `name` |
| `400 name_invalid` | `POST` | `name` empty, longer than 32 bytes, or containing a control character |
| `409 key_limit` | `POST` | four keys already exist |
| `500 store_failed` | `POST`, `DELETE` | NVS write failed, hashing failed, or no unique id in 8 attempts |
| `500 out_of_memory` | `GET`, `POST` | the JSON response could not be built |
| `400 key_id_required` | `DELETE` | no query string, no `id`, an `id` longer than 8 characters, or a query of 40 bytes or more |
| `400 key_id_invalid` | `DELETE` | `id` shorter than 8 characters, empty included |
| `404 key_not_found` | `DELETE` | no key with that id |

**Log lines.** Tags are `slate_state`, `slate_action` and `slate` (`main.c`).

The store could not start, so every binding and publish fails with `ESP_ERR_INVALID_STATE`:

- `E slate_state: no memory for the store lock`
- `E slate: state store degraded: <err> — continuing`

The bus could not start, so every action is refused with `ESP_ERR_INVALID_STATE` and the providers' action registrations fail (most providers then log `semantic action dispatch unavailable: <err>` under their own tag):

- `E slate: action bus degraded: <err> — continuing`

A rebuild was refused, the previous binding set stays active and the caller must not activate its tree:

- `E slate_state: binding <n> is not a usable provider/resource pair` (empty or over-long id, or bad kind)
- `E slate_state: <provider>:<resource> is bound as both <kind> and <kind>`
- `E slate_state: more than 256 distinct resource(s) bound`
- `E slate_state: no memory for <n> bound resource(s)`

A rebuild succeeded but a provider did not take its new set:

- `E slate_state: no memory to publish the subscription set; providers keep the old one`. The store holds the new set while providers keep watching the old one until the next rebuild; publishes for newly bound resources are accepted, for dropped ones refused.
- `W slate_state: provider "<id>" refused <n> resource(s): <err>`. The provider's `subscribe` returned an error; its status is what the tiles show.

An action did not complete; the tile reverts and shows its error for 1.5 s:

- `W slate_action: action <id> on <provider>:<resource> timed out` (no confirming snapshot within 3 s)
- `W slate_action: <provider> action <id> failed: <error>` (the adapter reported failure; `no reason given` when it passed none)
- `W slate_action: provider <provider> unavailable: <error>` (the adapter reported a disconnect while actions were pending; `transport disconnected` when it passed no reason)

The key routes could not be registered:

- `E slate: integration management unavailable: <err> — continuing`

Confirmations, supersessions and ignored late or duplicate results are logged at debug level only.

## Tests

Both self-tests run at boot when their flag is set, before any real provider registers, and log `selftest: <description> PASS|FAIL` per check and a count at the end. How to build and run them is in the [testing guide](../guides/testing.md#firmware-self-tests). CI's `firmware (development)` job compiles both (`SLATE_STATE_SELFTEST` and `SLATE_ACTION_SELFTEST` are in `.github/workflows/ci.yml`); nothing runs them without a panel. An image built with them lists the fixture providers `st-alpha`, `st-beta` and `action-test` in `GET /status`, because registration is permanent.

- **`SLATE_STATE_SELFTEST`** (`slate_state_selftest()` in `slate_state.c`), with two fixture providers and a provider id nobody registers: registration refusals; binding a mixed set with a duplicate pair and each provider receiving its subset; refusal of contradictory kinds and empty ids leaving the active set alone; every presentation (`missing`, `missing_provider`, `ok`, `unavailable`, `stale`, `incompatible`); publish refusals for unbound pairs, another provider's pair, the wrong kind, out-of-range values, empty text and inverted ranges, none disturbing the last value; capability masking and the 0 to 100 fill; the measurement-to-category fill; per-provider staleness and error reasons; coalescing in the drain; carry-over across a rebuild, including an undelivered change; dropping on rebind and release; no allocation for collapsed duplicates; the 256-pair cap counted on pairs rather than bindings; and 100 alternating rebuild cycles returning internal and PSRAM heap to their starting values. It enforces [invariants 4 and 5](../invariants.md).
- **`SLATE_ACTION_SELFTEST`** (`slate_action_selftest()` in `slate_action.c`), with the real store and a fixture adapter: refusal of unadvertised capabilities, bad enums, out-of-range values, values on parameterless actions, unavailable and read-only resources; typed values at the adapter; optimistic toggle; delivery success not confirming state, except for an action whose state is already reported (`set_power` to the current power, `stop` on a cover at rest), which it does confirm, and not for an `open` sent to a cover closing from 100; confirmation and supersession by snapshots; explicit failure, transport refusal and timeout each producing `error` that expires; per-provider disconnect; a newer action superseding an older one; scene activation's `success` phase. It enforces [invariants 1, 2 and 3](../invariants.md).

The UI self-test (`SLATE_UI_SELFTEST`, in `slate_ui.c`) also drives the bus through a `ui-fixture` provider, from a tile tap to the rendered pending, error and confirmed states; it is described in `dashboard-technical.md`. The `direct` self-test (`SLATE_DIRECT_SELFTEST`) checks that a bus action with no attached consumer fails immediately.

Not covered: no host test exercises these components. Nothing tests `slate_integrations` (the key routes, their error codes, or the WebSocket closure on revoke) beyond compiling it. The subscription-set allocation failure, the `subscribe` error path, the 12-provider cap and concurrent publishing from several tasks are not tested.

## See also

- [DESIGN.md §5.1](../DESIGN.md#51-provider-boundary), [§5.2](../DESIGN.md#52-normalized-resources-and-state), [§5.3](../DESIGN.md#53-actions-and-optimistic-state): the reasoning
- [ADR-3](../decisions/architecture.md#adr-3-integrations-are-providers-behind-a-neutral-core): why integrations are providers behind a neutral core
- [API.md](../API.md#providers-and-get-resources): provider entries, `GET /resources`, the normalized vocabulary and External API keys on the wire
- [Invariants](../invariants.md): 1 to 5
- `dashboard-technical.md`: the tree, the rebuild and how tiles render presentations and action phases
- `direct-technical.md`, `home-assistant-technical.md`, `shelly-technical.md`, `onkyo-technical.md`, `tuya-technical.md`: the five providers
