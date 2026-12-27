# Tuya: technical

The `tuya` provider polls Tuya and Smart Life devices through the Tuya OpenAPI over HTTPS and sends their commands there. It lives in `firmware/components/slate_tuya/` as three modules: `slate_tuya.c` (the provider: tasks, device tables, routes, catalog, lifecycle), `slate_tuya_client.c` (the signed HTTPS client and token lifecycle) and `slate_tuya_map.c` (the pure mapping between Tuya data points and Slate snapshots and commands; no ESP-IDF, FreeRTOS or network calls). The provider boundary it implements is in [providers-technical.md](providers-technical.md); the routes are specified in [API.md](../API.md#tuya).

## Data flow

### Tasks and ownership

`slate_tuya_init()` (called from `start_api()` in `firmware/main/main.c`) creates two tasks, registers the provider with the state store (`subscribe`) and the action bus (`dispatch`), sets the status to `unconfigured`, registers `catalog_append` as the `tuya` resource catalog with `slate_api_resources_register()`, and mounts `GET`, `POST` and `DELETE /api/v1/tuya` with device-token authentication. `slate_tuya_start()` (called from `start_network()` right after `slate_wifi_init()`, whether or not the station has connected; it reads `slate_wifi_status()` for that) creates the command queue, subscribes to `SLATE_WIFI_EVENT` and creates the poller.

| Task | Name | Owns |
|---|---|---|
| poller | `slate_tuya` | the live client `s_client`, the device table `s_devices`, the resource table `s_entries`, every cloud call for state and actions |
| catalog | `slate_tuya_cat` | a throwaway client per catalog refresh |
| configure | `slate_tuya_cfg` | a throwaway client per credential test; the NVS writes for `POST` and `DELETE /tuya` |

All three run at priority 4 with 8192-byte stacks. Nothing but the poller reads or writes the device and resource tables, so no lock is held across an HTTPS round trip. `subscribe()` (on the LVGL task) only builds new tables and hands them over under `s_bind_lock`; `dispatch()` only copies a `command_t` into `s_commands`.

### Credentials and the epochs

Two counters. `s_intent_epoch` says that a request arrived: `intent_enqueue()` advances it when `configure_handler` or `disconnect_handler` puts a job on `s_config_jobs`, and only if the job was queued, so a request refused for its body or as busy moves nothing. Besides `intent_enqueue()`, which reads it to number the next job, only the configure task reads it, to tell whether a newer request has superseded a job (`intent_is_current_locked()`). `s_credentials_epoch` says that the stored credentials changed: `credentials_commit_locked()` advances it under `s_mutation_lock`, in the same critical section as a successful `slate_store_tuya_set()` or a `slate_store_tuya_clear()` after which no set is stored, and it is the only epoch the poller, the catalog and the action path compare against. They read it and the store under the same lock, so a client is never built from one set and labelled with another. A refused or failed request changes neither the store nor this epoch, except a `DELETE` that erased some fields before it failed, which advances it as described under Clear.

Every unit of cloud work carries the credentials epoch it started under: the poller's pass, each queued action (`command_t.credentials_epoch`) and each catalog job. `epoch_work_begin()` and `epoch_work_end()` mark the poller or the catalog task as busy in `s_active_epoch[]`, and the epoch is checked before and after every call (`epoch_is_current()` on the poller, which also requires the client's epoch to match and a set to be stored; a direct comparison with `s_credentials_epoch` in the catalog task); work whose epoch has moved is dropped. An action whose epoch moved before the poller took it, or that `run_action()` finds stale, is answered `stale_configuration`.

- **Set.** `configure_handler` validates the four fields, including the UID's characters with `slate_tuya_client_uid_valid()`, and parks the HTTP request (`httpd_req_async_handler_begin`) on `s_config_jobs` (length 2). `configure_task` answers a job a newer request has already superseded with `409 stale_configuration` before any cloud call. Otherwise `run_set()` runs `slate_tuya_client_test()`, which builds its own client, acquires a token and fetches `/v1.0/users/{uid}/devices`. Under `s_mutation_lock`, if the test passed and the job is still the newest, it writes the set with `slate_store_tuya_set()` and, when that succeeds, advances the credentials epoch and clears the catalog with `reset_catalog()` in the same step; a job superseded by then is answered `409 stale_configuration`. After the lock it sets the status to `connecting`, wakes the poller with `CMD_WAKE` and answers `204`. Stored credentials are not touched on any failure.
- **Clear.** `disconnect_handler` only queues a `CONFIGURE_CLEAR` job. `run_clear()`, if the job is still the newest, calls `slate_store_tuya_clear()` under `s_mutation_lock`; when no set is stored afterwards (every field erased, or only some), it advances the credentials epoch and clears the catalog in the same step. After the lock it empties `s_commands` and `s_catalog_jobs`, waits in `mutation_barrier()` until no task is still working under an older epoch, sets the status to `unconfigured`, fails pending actions with `slate_action_provider_unavailable(…, "unconfigured")` and wakes the poller. It answers `204`, or `500 store_failed` when any erase failed, even if the provider has already stopped; an erase that removed nothing leaves the provider as it was.
- **Reconciliation.** At the top of every loop the poller calls `reconcile_client()`: under `s_mutation_lock` it reads whether a set is stored, the credentials epoch and, when a rebuild is due, the set itself with `slate_store_tuya_get()`. With no stored set it destroys `s_client`; with a stored set and a client built under another epoch it builds a new client, sets the status to `connecting`, clears `s_swept`, resets the time of the last device-list fetch and, if Wi-Fi is up, asks the catalog task for a refresh. The device and resource tables survive a credentials change.

### Bindings

`subscribe(resources, count)` splits each resource id with `decode_resource_id()` into a base device id and a humidity flag, drops ids it cannot parse (`ignoring unparseable resource id …`), deduplicates devices, and leaves the new tables in `s_pending_*`, replacing any set the poller has not adopted. It then pokes the poller with `CMD_SWEEP`. `adopt_pending()` on the poller copies across, for every device and resource present in both sets, what was already learned (name, category, data-point layout, reachability, retry times, `ever_read`, capabilities, last value), resets the sweep cursor, and clears `s_swept` only when a device is new. `count == 0` releases the tables.

### The poller loop

`poller_task` repeats: reconcile the client, adopt a pending binding set, then wait on `s_commands` until the next sweep is due. An action is run at once if Wi-Fi is up, a client exists, something is bound, its deadline has not passed and its epoch is current; otherwise it is answered with the first of `offline`, `not_bound`, `expired` or `stale_configuration` that applies, in that order. Every action taken off the queue gets a result. `CMD_SWEEP` and `CMD_WAKE` make the sweep due now. The queue is drained before any sweep. When at least one resource is bound, Wi-Fi is up and a client exists, `sweep()` calls `poll_device()` once per device, round-robin from `s_cursor`, and stops early whenever an action is waiting; then `update_status()` runs and the next sweep is scheduled `POLL_INTERVAL_MS` (5000 ms) later. With nothing bound the poller makes no cloud calls; it only recomputes the status every 5 s.

`poll_device()` does, for one device:

1. If the device's name and category are unknown (`info_known`), the device's own retry time has passed, and the client has not fetched the list yet or its last list fetch is at least `RETRY_BACKOFF_MS` (60 s) old, `refresh_device_list()` fetches `/v1.0/users/{uid}/devices` and fills every bound device that appears in it. A device that is not in the account stays unknown and is asked about again at most once a minute.
2. If the category is known and the data-point layout is not, or classified as unsupported, and the device's retry time has passed, `refresh_specification()` fetches `/v1.1/devices/{id}/specifications` and maps it with `slate_tuya_map_specification()`. The retry time is set 60 s ahead whatever the outcome. A layout that maps is kept for the life of the binding and not fetched again.
3. Without a known, supported layout the device is marked unreachable and nothing is published.
4. Otherwise it fetches `/v1.0/devices/{id}/status`. On failure the device becomes unreachable and every resource on it that has ever been read is republished with `available = false` and its last value. On success, for each resource on the device, `slate_tuya_map_status()` builds a snapshot; a snapshot that maps is published available and remembered in `entry_t.last`, one that does not is republished unavailable.

A resource is published only once it has been read (`entry_t.ever_read`); until then the store has nothing for it and the tile shows the `tuya:<id>` placeholder. The provider never reads the `online` field of the device list: availability means only that the status call succeeded.

### Actions

`dispatch()` runs on the caller's task and never blocks. It refuses with `ESP_ERR_INVALID_STATE` when the poller never started, no credentials are stored, Wi-Fi is down or the status is `unconfigured`; with `ESP_ERR_INVALID_ARG` for an action outside `toggle`, `set_power`, `set_brightness`, `set_color_temperature`, `open`, `stop`, `close`, `set_position` or a value of the wrong type; and with `ESP_ERR_NO_MEM` when the 8-slot queue is full. Otherwise it copies the request with the current credentials epoch and a deadline 2.8 s ahead and puts it at the back of `s_commands`, so taps run in the order they were made. They still go ahead of sweep work: the poller drains the queue before a sweep, and a sweep stops before the next device when an action is waiting. The action bus's own timeout is 3 s.

`run_action()` on the poller checks, in order: epoch and deadline, a resource id without the `/humidity` suffix, a binding for it, a known supported layout; resolves `toggle` on a light to `set_power` with the opposite of the last published `on`, and on a cover to `close` when the last published position is above 0 and `open` when it is 0 (a resource that has never been read, a cover whose position is unknown, or a sensor is answered `no_state`); builds the body with `slate_tuya_map_command()`; checks epoch and deadline again; and sends `POST /v1.0/devices/{id}/commands` with `slate_tuya_client_request_until()`. That call uses only a token that is already fresh, never acquires or retries one, drops a token the cloud rejects so the next sweep acquires a new one, and bounds both the client mutex wait and the HTTP timeout by the remaining time to the deadline, so a command cannot reach the cloud after the bus has given up. If the epoch moved while the command was in flight, the action is answered `stale_configuration`; otherwise success is acknowledged with `slate_action_result(…, true, NULL)` and the device is polled at once with `poll_device()`, so the confirming snapshot does not wait for the next sweep ([DESIGN.md §5.3](../DESIGN.md#53-actions-and-optimistic-state)). A failed command does not change the provider status; only the sweep sets it. The result reasons are listed under [Failure modes](#failure-modes).

A Wi-Fi loss fails every pending Tuya action with `slate_action_provider_unavailable(…, "offline")` ([invariant 2](../invariants.md)). Results the bus has already timed out are ignored by the bus ([invariant 3](../invariants.md)), and an action the resource does not advertise never reaches `dispatch()` ([invariant 1](../invariants.md)).

### The picker catalog

`GET /resources?provider=tuya` answers `409 provider_unconfigured` while the status is `unconfigured`; otherwise `slate_api` calls `catalog_append()`, which copies the cached list into the response under `s_catalog.lock` and reports its `catalog_state`. When the cache is `empty`, in `error`, or `ready` and older than `CATALOG_FRESH_MS` (60 s), and no refresh is pending, it queues a job on `s_catalog_jobs` (length 1); the state becomes `loading`, except that an `error` is reported once more before it does. A refresh is also requested when the poller builds a new client.

`catalog_task` runs `fetch_catalog()`: a new client from the stored set, `/v1.0/users/{uid}/devices`, and for every device whose category classifies, `/v1.1/devices/{id}/specifications`, one at a time, each on a new TLS connection. A device is listed when its layout maps and can publish: a light with a switch reading, a cover with `control` or `percent_state`, a plug with `cur_power`, and a temperature/humidity sensor as up to two entries, `<id>` named after the device (only when it reports temperature) and `<id>/humidity` named `<name> humidity`. A device id that is not a valid resource id is skipped (`catalog omitted malformed device id`). A device whose specification request fails for any reason but lack of memory or a network, auth or quota kind is skipped and counted: usually the cloud refusing that device alone, or a path the client refuses, which logs `kind 0` (`catalog skipped <id>: specification <error> (kind <n>)`). So is a device whose specification is malformed (`catalog skipped <id>: specification does not map (<error>)`). A device whose layout the panel does not support (`ESP_ERR_NOT_SUPPORTED` from the mapping, such as a plug with no `cur_power`), or that maps but yields no entry, is left out silently and not counted. The walk goes on with the next device. Once `CATALOG_RESOURCE_CAP` (256) entries are listed, the walk stops before the next device's specification call and keeps what it has (`catalog truncated at 256 resources`); a sensor's `<id>/humidity` entry can also be the one cut off, after its specification was fetched. Entries carry the device's app name (or its id when the name is empty), no area, `available: true`, the capabilities the layout implies and a placeholder state; [API.md](../API.md#the-tuya-provider) shows the shape. Any failure (an error on the token or device-list request, a list that is not an array, a specification request failing with a network, auth or quota kind or for lack of memory, an epoch change, or nothing listed while at least one device was skipped and counted) discards the whole new list and the cache keeps the previous list. Under the same epoch the state becomes `error`, with the failure kind kept in `s_catalog_error_kind` for `update_status()`; when only malformed specifications were skipped the kind kept is API and no `catalog refresh failed` line is logged; after an epoch change the state is left alone and, with credentials stored, another refresh is requested. A successful refresh clears that kind. Every refresh that ends under the current epoch wakes the poller.

The editor rejects a response whose `catalog_state` is not one of the four values, or that has no `resources` array, as `malformed_catalog` rather than showing an empty account ([invariant 12](../invariants.md)). While a Tuya catalog answers `empty` or `loading`, the picker keeps asking for up to a minute; the timing is in [editor-technical.md](editor-technical.md#editing-a-draft), what the user sees in [tuya-user.md](tuya-user.md#in-the-device-list).

### Status

`classify_failure()` reacts to each failed sweep call (device list, specification, status); a failed action does not call it. A network kind sets `offline` at once; an auth or quota kind sets `error` with reason `auth` or `quota` and logs it; an API kind sets `error` without a reason. `update_status()` then recomputes the status after each sweep, in this order:

| Condition | Status |
|---|---|
| no stored credentials | `unconfigured` |
| Wi-Fi down | `offline` |
| an auth, quota or API failure in this sweep | `error` |
| nothing bound | `online`, or `offline` / `error` when the last catalog refresh failed with a network / other kind |
| bound, first sweep not finished since a new client or a new device | `connecting` |
| a network failure in this sweep | `offline` |
| every device answered | `online`, or `degraded` when the last catalog refresh failed |
| some answered | `degraded` |
| none answer, some have | `offline` |
| none has ever answered | `error` |

The reason comes from the sweep's failure kind when the sweep had one (so an API kind gives none), else from the catalog's; it is `auth`, `quota` or none, and the store keeps it only with status `error`. A device whose category or layout is unsupported is never reachable, so a dashboard that binds only such devices settles on `error` with no reason. Wi-Fi events set `connecting` (on connect) and `offline` (on loss) directly, both only with credentials stored; a loss also fails pending actions. A stored `POST /tuya` sets `connecting` and a `DELETE /tuya` that left no set stored sets `unconfigured`. Statuses other than `online` and `degraded` stale the provider's resources ([DESIGN.md §5.2](../DESIGN.md#52-normalized-resources-and-state)).

## Schema

### Requests to the Tuya cloud

The host comes from the region:

| Region | Host |
|---|---|
| `us` | `openapi.tuyaus.com` |
| `eu` | `openapi.tuyaeu.com` |
| `cn` | `openapi.tuyacn.com` |
| `in` | `openapi.tuyain.com` |
| `ueaz` | `openapi-ueaz.tuyaus.com` |
| `weaz` | `openapi-weaz.tuyaeu.com` |

`REGIONS` in `slate_tuya_client.c` and `region_known()` in `slate_tuya.c` list the same six and must change together.

| Request | Used for |
|---|---|
| `GET /v1.0/token?grant_type=1` | acquiring a token |
| `GET /v1.0/token/{refresh_token}` | refreshing it |
| `GET /v1.0/users/{uid}/devices` | the credential test, the poller's names and categories, the catalog |
| `GET /v1.1/devices/{id}/specifications` | the `functions` and `status` schemas of one device |
| `GET /v1.0/devices/{id}/status` | one device's current data-point values |
| `POST /v1.0/devices/{id}/commands` | one command, body `{"commands":[{"code":…,"value":…}]}` |

Every request carries the headers `client_id` (the Access ID), `sign`, `sign_method: HMAC-SHA256` and `t` (wall-clock milliseconds from `time(NULL)`), plus `access_token` on every call except the two token calls and `Content-Type: application/json` with a body. `sign` is the uppercase hex HMAC-SHA256, keyed with the Access Secret, of `client_id + [access_token] + t + METHOD "\n" sha256_hex(body) "\n" "\n" URL`: no nonce, no signed headers (hence the empty line), the SHA-256 of an empty body when there is none, and `URL` the path with its query parameters sorted by key in byte order (at most 8 pairs). The Access Secret never leaves the panel.

`slate_tuya_client` sends one request per connection (no keep-alive, no redirects), verifies the server against the ESP-IDF certificate bundle, times out after 10 s, and reads at most 16383 bytes of response (`BODY_MAX` − 1); a response that announces or delivers more is refused, never parsed truncated. The device list is fetched in one request with no paging, so an account whose list exceeds that size cannot be configured or catalogued. A request path is checked by `request_path_valid()` (one leading `/`, unreserved characters in path segments, no `.` or `..` segments, a restricted query alphabet), and the UID by `path_segment_valid()` when a client is created. The `{"success","code","msg","result"}` envelope is unwrapped by `parse_envelope()`; a success with no `result` is an error.

**Tokens.** A client holds one access token and one refresh token. `token_fresh()` treats the token as usable until 80% of its `expire_time` has passed (measured on `esp_timer`, not wall time). `ensure_token()` then refreshes it, and on a refused refresh discards both tokens and acquires a new one. A request through `slate_tuya_client_request()` (sweep, catalog and credential test) that is answered with token code 1010, 1011, 1012 or 1400 drops the access token and retries exactly once; on the action path (`slate_tuya_client_request_until()`) a rejected token is dropped without a retry and the call fails as `SLATE_TUYA_ERR_NOT_READY`. Tokens longer than 96 characters are refused rather than truncated, token buffers are wiped after use, and paths under `/v1.0/token/` are logged as `/v1.0/token/<redacted>`.

**Failure kinds.** `slate_tuya_error_kind_t` classifies every failure:

| Kind | Log number | From |
|---|---|---|
| `SLATE_TUYA_ERR_NETWORK` | 1 | DNS, TLS, timeout; HTTP 429 or 5xx; Tuya code 1013 (request time invalid, which on the panel means SNTP has not synced yet); an action's deadline on the action path |
| `SLATE_TUYA_ERR_AUTH` | 2 | HTTP 401 or 403; Tuya codes 1001, 1002, 1004, 1005, 1010, 1011, 1012, 1400 |
| `SLATE_TUYA_ERR_QUOTA` | 3 | Tuya code 1106 (permission deny), 28841001–28841004 (cloud development plan), 28841101–28841106 (API subscription) |
| `SLATE_TUYA_ERR_API` | 4 | any other Tuya code, any other non-2xx status, an unparseable or oversized reply, a short read (fewer bytes than the announced length, which `perform()` treats like an oversized reply), a local construction failure |
| `SLATE_TUYA_ERR_NOT_READY` | 5 | the action path only: the client holds no fresh token, or the cloud rejected the token it sent, which is then dropped; the next sweep acquires a new one |

There is no rate limiter of its own. The request rate is what the loop makes it: one status request per bound device per sweep with 5 s between sweeps, one specification per device per binding (60 s apart while it fails), at most one device-list request a minute while a bound device is unknown, a token grant or refresh when 80% of a token's life has passed, and per catalog refresh one token grant, one device list and one specification per mappable device. Cloud throttling arrives as HTTP 429 (classified network, the provider goes `offline` and retries on the next sweep) or as a quota code (`error`, reason `quota`).

### Resource ids

A resource id is a Tuya device id, or a device id followed by `SLATE_TUYA_HUMIDITY_SUFFIX` (`/humidity`) for the second reading of a temperature/humidity sensor. No other `/` is accepted, except that `decode_resource_id()` does not look for one before a `/humidity` suffix, so `a/b/humidity` decodes to the device `a/b`. `decode_resource_id()` and `encode_resource_id()` enforce the 63-character `SLATE_RESOURCE_ID_MAX` on the whole id, suffix included, and refuse rather than truncate. The binding format is in [CONFIGURATION.md](../CONFIGURATION.md#which-tuya-devices-can-be-bound).

### Data-point mapping

`slate_tuya_classify()` maps the device list's `category`:

| Categories | Class | Kind |
|---|---|---|
| `dj`, `dd`, `fwd`, `gyd`, `xdd` | `SLATE_TUYA_CLASS_LIGHT` | `light` |
| `cl`, `clkg` | `SLATE_TUYA_CLASS_COVER` | `cover` |
| `wsdcg`, `zndb` | `SLATE_TUYA_CLASS_SENSOR_TEMP_HUM` | `sensor` |
| `cz`, `pc` | `SLATE_TUYA_CLASS_SENSOR_POWER`, only with a `cur_power` status code | `sensor` |

Anything else is `SLATE_TUYA_CLASS_UNSUPPORTED` and is never published. `slate_tuya_map_specification()` fills a `slate_tuya_dps_t` by data-point `code`, never by DP number: readings (`has_*`) come only from the `status` schema and commands (`can_*`) only from the `functions` schema. For lights it records which alias of each code the device uses, so a command names the code the device declared.

| Class | Codes (aliases in order) | Snapshot | Capabilities and commands |
|---|---|---|---|
| light | `switch_led`, `switch`, `switch_led_1` | `on`; required, a light without it publishes nothing | `toggle`, `set_power` when commandable |
| light | `bright_value_v2` (default range 10–1000), `bright_value` (25–255) | brightness 0–100: 0 at or below the range minimum, otherwise `round(raw × 100 / max)`, capped at 100 | `set_brightness` when reported and commandable: 0% sends the minimum, otherwise `round(p × max / 100)` clamped to the range |
| light | `temp_value_v2` (0–1000), `temp_value` (0–255) | colour temperature mapped linearly onto 2700–6500 K | `set_color_temperature` when reported and commandable, the inverse mapping with clamping |
| cover | `control`, `percent_control`, `percent_state` | position 0–100 from `percent_state`; motion always `idle` | `open`, `stop`, `close` from `control` (values `open`, `stop`, `close`); `toggle` with `control` once a snapshot carries a position (in the catalog, with `control` and `percent_state`). TODO(owner): the direction assumes `percent_state` is per cent open, as the position mapping does; some `cl` devices report the inverse, and no real cover has been tried; `set_position` 0–100 from `percent_control` |
| temp/hum | `va_temperature`, `va_humidity` | °C on the bare id, % on `/humidity`; a device with only humidity reports it on the bare id too | none |
| power | `cur_power` | W | none |

A declared `min` and `max` in a code's `values` replace the default range when `min < max`. Sensor readings are multiplied by 10^-`scale` from the code's `values`, with `scale` 0–6, and by 0.1 when the device declares none. A missing optional light reading is published as absent; a missing required reading fails the snapshot, which the poller publishes as unavailable.

### Stored on the panel

`slate_store` keeps the set in the NVS namespace `slate`, under the private keys `tuya_rg` (region, at most 8 characters), `tuya_aid` (Access ID, 32), `tuya_sec` (Access Secret, 64) and `tuya_uid` (UID, 64). The four are written with one handle and one commit, read together, and count as set only when all four exist. `slate_store_tuya_clear()` erases each with its own commit, tries all four even when one fails, and returns the first error; once any of them is erased, `slate_store_tuya_is_set()` answers false, as the next boot would. No generic store accessor can read them, `GET /tuya` returns only `configured`, `region` and `uid`, and RAM copies of the Access ID and Access Secret are wiped with `explicit_bzero()` after use (the region and UID are not; the UID stays in `s_uid`). Tokens, device names, layouts and the catalog live only in RAM and are rebuilt after a restart. A factory reset erases the set.

## Interfaces

| Function | Header | Does |
|---|---|---|
| `slate_tuya_init()` | `slate_tuya.h` | registers the provider, the catalog and the routes; starts the catalog and configure tasks. `ESP_ERR_INVALID_STATE` on a second call |
| `slate_tuya_start()` | `slate_tuya.h` | creates the command queue, the Wi-Fi handler and the poller. `ESP_ERR_INVALID_STATE` before `init` or on a second call; on failure everything it created is undone |
| `slate_tuya_selftest()` | `slate_tuya.h` | the self-test; only with `SLATE_TUYA_SELFTEST` |
| `slate_tuya_client_create()`, `slate_tuya_client_destroy()` | `slate_tuya_client.h` | a client for one region and credential set; no I/O at creation; destroy wipes the credentials |
| `slate_tuya_client_request()` | `slate_tuya_client.h` | one signed request with token management and one retry on a rejected token; returns the `result` subtree |
| `slate_tuya_client_request_until()` | `slate_tuya_client.h` | the action path: a fresh token only, no retry, a rejected token dropped, bounded by a monotonic deadline |
| `slate_tuya_client_uid_valid()` | `slate_tuya_client.h` | whether a UID can be signed into a request path (RFC 3986 unreserved characters); `POST /tuya` refuses one that cannot |
| `slate_tuya_client_test()` | `slate_tuya_client.h` | token plus one device list, on a throwaway client |
| `slate_tuya_classify()`, `slate_tuya_map_specification()`, `slate_tuya_map_status()`, `slate_tuya_map_command()` | `slate_tuya_map.h` | the mapping above |
| `slate_tuya_map_functions()` | `slate_tuya_map.h` | the same mapping with one array used as both schemas; only the self-test calls it |

The provider id is `SLATE_TUYA_PROVIDER_ID` (`"tuya"`). The routes, their request body and their refusals are specified in [API.md](../API.md#tuya); the catalog response in [API.md](../API.md#the-tuya-provider).

## Configuration

There is no Kconfig option and no setting in the dashboard; the only runtime configuration is the credential set above. The build flag `SLATE_TUYA_SELFTEST` compiles the self-test ([testing guide](../guides/testing.md#firmware-self-tests)). The limits are compile-time constants:

| Constant | File | Value |
|---|---|---|
| `POLL_INTERVAL_MS` | `slate_tuya.c` | 5000 ms between sweeps |
| `RETRY_BACKOFF_MS` | `slate_tuya.c` | 60000 ms before asking again for an unknown device or an unmapped layout |
| `CATALOG_FRESH_MS` | `slate_tuya.c` | 60000 ms a catalog is served without a refresh |
| `CATALOG_RESOURCE_CAP` | `slate_tuya.c` | 256 catalog entries |
| `COMMAND_QUEUE_LEN` | `slate_tuya.c` | 8 queued actions |
| `ROUTE_BODY_MAX` | `slate_tuya.c` | 384 bytes of `POST /tuya` body, `413` at or above |
| action deadline | `dispatch()` in `slate_tuya.c` | 2.8 s after dispatch |
| `TASK_STACK`, `TASK_PRIORITY` | `slate_tuya.c` | 8192 bytes, 4 |
| `HTTP_TIMEOUT_MS` | `slate_tuya_client.c` | 10000 ms per request |
| `BODY_MAX` | `slate_tuya_client.c` | 16384-byte response buffer, 16383 bytes of body |
| `TUYA_KELVIN_MIN`, `TUYA_KELVIN_MAX` | `slate_tuya_map.c` | 2700 K, 6500 K |

## Failure modes

### Route refusals

`POST /tuya`, with the editor's sentence from `tuyaError()` in `editor/src/ui/IntegrationsDialog.tsx`:

| Status and code | Cause | Editor |
|---|---|---|
| `400 empty_body`, `400 truncated`, `413 too_large`, `400 invalid_json` | the body is missing, cut short (including not all arrived 5 s after reading started, `slate_api_recv_body()`), 384 bytes or more, or not a JSON object | `Tuya could not be configured (<code>).` |
| `400 region_required`, `region_unknown`, `access_id_required`, `access_id_too_long`, `secret_required`, `secret_too_long`, `uid_required`, `uid_too_long` | a missing, unknown or over-long field | `Check the four fields.` |
| `400 uid_invalid` | the UID has a character other than `[A-Za-z0-9._~-]`, usually an e-mail address, or is `.` or `..` (`slate_tuya_client_uid_valid()`) | `The app account UID is the ID shown on iot.tuya.com under the linked app account, not an e-mail address.` |
| `422 tuya_auth_failed` | the test failed with an auth kind | `Tuya rejected those credentials.` |
| `422 tuya_quota` | the test failed with a quota kind | `Tuya cloud subscription or quota problem — check iot.tuya.com.` |
| `502 tuya_unreachable` | the test failed with a network or API kind | `Could not reach the Tuya cloud.` |
| `503 tuya_busy` | the configure queue (2) is full | `Panel busy — try again.` |
| `409 stale_configuration` | a newer `POST` or `DELETE` was queued before this one was stored; checked before the test and again before the write | `Tuya could not be configured (stale_configuration).` |
| `500 store_failed` | `slate_store_tuya_set()` failed | `Tuya could not be configured (store_failed).` |
| `500 out_of_memory` | no memory for the job or the response | `Tuya could not be configured (out_of_memory).` |

`DELETE /tuya` answers `204`, or `409 stale_configuration`, `500 store_failed` (an erase failed; if any field was erased the provider has already stopped and is `unconfigured`, as after a restart, and if none was it keeps running), `503 tuya_busy` or `500 out_of_memory`; the editor shows `Tuya could not be disconnected. (<code>)`. `GET /tuya` has no refusal of its own beyond `500 out_of_memory`. `GET /resources?provider=tuya` adds `409 provider_unconfigured` and `500 out_of_memory`.

### Action results

`run_action()` and the poller answer a failed action with these reasons; every action the poller takes off the queue gets one, and none of them changes the provider status. The tile reverts; the reason appears only in the log line `tuya action <id> failed: <reason>` from `slate_action`.

| Reason | Cause |
|---|---|
| `offline` | when its turn came, Wi-Fi was down or there was no client |
| `expired` | its deadline had passed when the poller took it off the queue |
| `stale_configuration` | the credentials changed, or the client had not yet been rebuilt for them, before the poller took it; the credentials changed or the deadline passed before the request was sent; or the credentials changed while it was in flight |
| `unsupported_action` | a `/humidity` resource, a device whose layout is not known yet or not supported, an action the layout cannot express, or an action type the poller does not handle |
| `not_bound` | nothing is bound, or no bound resource has that id |
| `no_state` | `toggle` on a resource that has never been read, on a cover with no position, or on a sensor |
| `out_of_memory` | the command body could not be printed |
| `unreachable` | the request failed with a network kind, including a deadline reached in flight |
| `not_ready` | the client held no fresh token, or the cloud rejected the token; the next sweep acquires a new one |
| `cloud_error` | any failure but the network and not-ready kinds: the cloud refused the command (auth, quota or API kind), or a request that failed without a kind |

`slate_action_provider_unavailable()` fails pending actions with `offline` on Wi-Fi loss and `unconfigured` on `DELETE /tuya`; its log line is `provider tuya unavailable: <reason>`. A refusal in `dispatch()` reverts the tile immediately.

### Provider status

The status and reason values are those of [Status](#status); the editor's sentences for `auth` and `quota` come from `providerReason()` in `editor/src/lib/providers.ts`, and every other reason would read `Tuya reported <reason>. Reconnect the integration if the problem continues.` What the user sees for each is in [tuya-user.md](tuya-user.md).

### Log

Tags `slate_tuya` and `slate_tuya_client`; kinds are printed as the numbers in the kind table.

- **Credentials or plan refused:** E `cloud rejected a call (kind <2|3>) — credentials or subscription`, preceded by W `<path>: Tuya error <code> (<msg>)` with the cloud's code, or W `<path>: refusing HTTP <401|403> response`.
- **Cloud or network unreachable:** W `<METHOD> <path>: transport failed: <esp_err>`; W `<path>: refusing HTTP <status> response` for 429 and 5xx; W `<path>: Tuya error 1013 (…)` while the clock is not synced.
- **Token trouble:** W `refresh refused; requesting a fresh token`; W `<path>: token rejected; re-acquiring and retrying once`; W `<path>: token rejected; dropped for the next sweep to replace` (an action); E `<path>: token response is missing fields or they are oversized`.
- **Replies the client will not use:** E `<METHOD> <path>: response over the 16383 B cap` (usually the device list of a large account, but also a reply shorter than its announced length); W `<path>: HTTP <status> with an unparseable body`; W `<path>: HTTP <status>, reply has no "success" field`; W `<path>: success with no "result"`.
- **Per device:** W `device list: <esp_err> (<kind>)`; W `specification for <id>: <esp_err> (<kind>)`; W `<id> stopped answering`; I `<id> (<category>) has no mapping yet` for a bound device of an unsupported category or layout.
- **Catalog:** W `catalog refresh failed (kind <kind>)`; W `catalog omitted malformed device id`; W `catalog skipped <id>: specification <esp_err> (kind <kind>)`; W `catalog skipped <id>: specification does not map (<esp_err>)`; W `catalog truncated at 256 resources`; W `catalog omitted humidity id that exceeds the resource bound`.
- **Bindings and publishing:** W `ignoring unparseable resource id <id>`; W `publish <id>: <esp_err>`.
- **Local faults:** E `cloud client build failed — continuing`; E `unknown Tuya region "<region>"`; E `no memory for the HTTP client`; E `no 16384 B for a response buffer`; E `<path>: query string cannot be canonicalised`; E `<path>: string-to-sign does not fit 1024 B`; E `<path>: URL does not fit <n> B`; E `mbedtls_md_hmac: -0x<code>`.
- **Start-up** (tag of `main.c`): E `Tuya provider degraded: <esp_err> — continuing` when `slate_tuya_init()` fails; E `Tuya poller unavailable: <esp_err> — continuing` when `slate_tuya_start()` fails.

## Tests

- **`editor/tests/tuya.test.ts`** (host): `normalizeResourceCatalog()` accepts a legacy response without `catalog_state` as `ready`, keeps all four states, and throws `malformed_catalog` for an unknown state or a missing `resources` array ([invariant 12](../invariants.md)); `providerReason()` gives distinct sentences for `auth` and `quota` and nothing when the reason is gone; `catalogPollDelay()` waits 500 ms, then 1000 ms, then 2000 ms, and its waits add up to exactly `CATALOG_LOADING_LIMIT_MS` over more than 20 attempts. How to run it is in the [testing guide](../guides/testing.md#editor-tests).
- **`SLATE_TUYA_SELFTEST`** (firmware, `slate_tuya_selftest()` in `slate_tuya.c`, run from `main.c` after `slate_tuya_init()` and before the poller starts). It runs `slate_tuya_client_selftest()`: three known signatures, Tuya's published worked examples among them, envelope handling for a 302, a 429 and a success without `result`, the classification of 1011, 1106, 28841004 and 1013, path validation against a second authority, `..` and an encoded `/`, and token-path redaction. It runs `slate_tuya_map_selftest()`: a light specification and a `set_power` body, a sensor whose readings appear only in the status schema, and a plain plug refused. Its own checks cover the `/humidity` split and its refusals, a maximum-length id round trip and an over-long humidity id refused, `slate_tuya_client_uid_valid()` accepting `eu1588925778000Abc_d-e.f~` and refusing an e-mail address, a space and `..`, the category table, one light snapshot with brightness 500 of 10–1000 mapped to 50%, a cover offering `toggle` with a position of 40 and none without a position, the store refusing a resource nothing binds, and the binding handover (deduplication, carry-over across a republish, an unparseable id dropped, `count == 0` releasing the tables). It needs no device, network or credentials, but it drives the live registration and moves the provider's status. CI compiles it in the `Compile hardware self-tests` step of `.github/workflows/ci.yml` and does not run it ([testing guide](../guides/testing.md#firmware-self-tests)).

Not covered by any test: the poller loop, the action queue's order, reconciliation and the epoch rules, `update_status()`, the routes and `configure_task`, the catalog task and its skipping and truncation, token refresh and expiry, the action deadline, the direction a cover `toggle` resolves to, cover mapping beyond its `toggle` and position, power mapping, colour-temperature scaling, sensor scales and the editor's Tuya dialog and picker messages. The data-point mapping has no host test; as the comments in `slate_tuya_map.h`, `slate_tuya.h` and `firmware/main/CMakeLists.txt` say, the self-test fixtures above are the only test it has.

## See also

- [tuya-user.md](tuya-user.md): what the user does and sees.
- [API.md: Tuya](../API.md#tuya) and [API.md: The Tuya provider](../API.md#the-tuya-provider): the routes and the catalog.
- [CONFIGURATION.md: Which Tuya devices can be bound](../CONFIGURATION.md#which-tuya-devices-can-be-bound): the binding.
- [providers-technical.md](providers-technical.md): the store, the action bus and provider statuses.
- [ADR-3](../decisions/architecture.md#adr-3-integrations-are-providers-behind-a-neutral-core) and [DESIGN.md §12](../DESIGN.md#12-security): why integrations are providers, and what leaves the LAN.
