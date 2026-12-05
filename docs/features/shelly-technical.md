# Shelly: technical

`firmware/components/slate_shelly` is the `shelly` provider: one FreeRTOS task that polls Shelly relays over plain HTTP on the LAN, publishes what they report as normalized snapshots, and carries out `toggle` and `set_power`. Its configuration is the set of resource ids the active dashboard binds; it stores nothing. Why it is shaped this way (the address in the resource id, discovered generations, one task owning the sockets, two timeouts, no authentication) is [DESIGN.md §5.9](../DESIGN.md#59-shelly-provider). The provider boundary, the state store and the action bus it plugs into are [providers-technical.md](providers-technical.md).

## Data flow

**Registration.** `start_api()` in `firmware/main/main.c` calls `slate_shelly_init()`, which creates `s_bind_lock`, registers a state provider `{ .id = "shelly", .subscribe = subscribe }` with `slate_state_provider_register()`, sets its status to `SLATE_PROVIDER_UNCONFIGURED`, and registers `dispatch` with `slate_action_provider_register()`. Registration happens even if the task later fails to start, so a `shelly` binding always resolves to a known provider. `start_network()` then calls `slate_shelly_start()`, which allocates the 4 KB response buffer `s_body` in PSRAM, creates the command queue `s_commands` (8 `command_t`), registers `wifi_event` for every `SLATE_WIFI_EVENT`, seeds `s_network_up` from `slate_wifi_status()`, and creates the task `slate_shelly` (`poller_task`, 6144-byte stack, priority 4). Any failure unwinds all of it, so `dispatch` never accepts a command no task will drain.

**Binding.** When a dashboard is applied, the store calls `subscribe()` on the UI task with every `shelly` resource id the dashboard binds (an empty set releases the tables). `subscribe()` parses each id with `parse_resource()`, deduplicates hosts into a `device_t` array and creates one `entry_t` per resource, both `heap_caps_calloc`'d in PSRAM. An id that does not parse is logged and dropped; the rest of the set survives. The new tables are placed in `s_pending_*` under `s_bind_lock`, which is held only for the pointer moves, replacing any set the task has not adopted yet, and a `CMD_SWEEP` poke is queued so the task wakes now rather than at its next interval.

**The poll loop.** `poller_task` runs forever:

1. `adopt_pending()` takes the pending tables if there are any. For each host already known it carries `generation`, `reachable` and `ever_reachable` across; for each resource id already known it carries `ever_read` and `last`. It resets the sweep cursor `s_cursor`, clears `s_swept` only when a host is new, logs the counts and calls `update_status()`. Adoption makes the next sweep due at once.
2. It waits on `s_commands` until the next sweep is due. A `CMD_ACTION` is run with `run_command()` when the network is up and something is bound, and otherwise answered with `slate_action_result(..., false, "offline")`. The loop goes back to step 1 after every queue item, so the queue is drained before any sweep.
3. `sweep()` calls `poll_device()` for each device in turn, starting at `s_cursor` and wrapping, and stops early as soon as a command is waiting. The cursor makes the next sweep resume where this one stopped, so a stream of taps cannot starve the devices at the end of the list. `s_swept` becomes true once every device has had a turn.
4. `update_status()` runs after the sweep, so the status describes what the devices just said.
5. The next sweep is due `POLL_INTERVAL_MS` (5000 ms) after the end of this one.

**Reading a device.** `poll_device()` first calls `probe_generation()` if the device's `generation` is 0: `GET http://<host>/shelly`, where a numeric `gen` of 2 or more means generation 2 and anything else that parses means generation 1. It then fetches `/rpc/Shelly.GetStatus` (generation 2) or `/status` (generation 1) and maps each entry of that device with `read_gen2()` or `read_gen1()`. A successful read sets `ever_read` and publishes the entry available; a field the answer does not carry publishes it unavailable, or not at all if it was never read. A failed probe or fetch marks the device unreachable, resets `generation` to 0 so the next answer is probed again (a relay swapped for another model keeps its binding), and publishes every entry of the device unavailable. `fetch_json()` makes one `esp_http_client` GET with redirects disabled and accepts only status 200 with a body that fits `BODY_MAX - 1` bytes and parses as JSON.

**Publishing.** `publish_entry()` publishes nothing for an entry whose `ever_read` is false: the store refuses a sensor snapshot with no value, and a light defaulting to off would be a false claim, so the tile keeps the `provider:resource` placeholder. Otherwise it calls `slate_state_publish()` with the entry's `last` value and the given availability. `ESP_ERR_NOT_FOUND` (the binding went away meanwhile) is ignored.

**Actions.** The action bus validates the capability, applies the optimistic state and calls `dispatch()` on the caller's task. `dispatch()` accepts only `SLATE_ACTION_TOGGLE` and `SLATE_ACTION_SET_POWER` with a boolean value, copies the request into a `command_t` and queues it without blocking. `run_command()` on the poller resolves the host, probes the generation if it is unknown, sends the request with `COMMAND_HTTP_TIMEOUT_MS` (2000 ms) and reports `slate_action_result()`. On success it calls `poll_device()` for that device straight away: the acknowledgement only says the request was taken, and the fresh snapshot is what confirms the tile ([DESIGN.md §5.3](../DESIGN.md#53-actions-and-optimistic-state)).

**Wi-Fi.** `wifi_event()` sets `s_network_up`. On `SLATE_WIFI_EVENT_DISCONNECTED` it calls `slate_action_provider_unavailable("shelly", "offline")`, which fails every pending Shelly action at once, and, if anything is bound, sets the status to `SLATE_PROVIDER_OFFLINE`, which stales every Shelly resource. While the network is down the loop does not sweep. On `SLATE_WIFI_EVENT_CONNECTED` the next sweep resumes polling and `update_status()` reports what the devices say.

## Schema

The resource id grammar `<host>/<role>:<index>` is specified in [Which Shelly devices can be bound](../CONFIGURATION.md#which-shelly-devices-can-be-bound); what `GET /resources?provider=shelly` returns is in [The Shelly provider](../API.md#the-shelly-provider). `parse_resource()` additionally enforces: a non-empty host of at most `SLATE_RESOURCE_ID_MAX` bytes, passed to the HTTP client verbatim and not validated as an address; a role of exactly `switch`, `power`, `voltage` or `temperature`; an index of exactly one decimal digit.

### State mapping

| Role | Snapshot | Generation 2 (`Shelly.GetStatus`) | Generation 1 (`/status`) |
|---|---|---|---|
| `switch` | `light`; `on`; `brightness` and `color_temperature` absent; capabilities `toggle`, `set_power` | `switch:<index>.output` (boolean) | `relays[<index>].ison` (boolean) |
| `power` | `sensor`; numeric, unit `W`, measurement `power`, category `power` | `switch:<index>.apower` | `meters[<index>].power` |
| `voltage` | `sensor`; numeric, unit `V`, no measurement, category `power` | `switch:<index>.voltage` | never read |
| `temperature` | `sensor`; numeric, unit `°C`, measurement `temperature`, category `temperature` | `switch:<index>.temperature.tC` | never read |

No snapshot carries a `name` or an `area`.

### Action mapping

| Action | Generation 2 | Generation 1 |
|---|---|---|
| `toggle` | `GET /rpc/Switch.Toggle?id=<index>` | `GET /relay/<index>?turn=toggle` |
| `set_power` true / false | `GET /rpc/Switch.Set?id=<index>&on=true` / `on=false` | `GET /relay/<index>?turn=on` / `turn=off` |

`toggle` is one request in both dialects rather than a read followed by an inverted write.

### Status

`update_status()` derives the provider status from the tables; what each status means to a client is in [Providers and `GET /resources`](../API.md#providers-and-get-resources).

| Condition, checked in order | Status |
|---|---|
| no entries | `unconfigured` |
| `s_network_up` false | `offline` |
| `s_swept` false | `connecting` |
| every device `reachable` | `online` |
| some device `reachable` | `degraded` |
| some device `ever_reachable` | `offline` |
| otherwise | `error` |

## Interfaces

`firmware/components/slate_shelly/include/slate_shelly.h`:

| Symbol | Does |
|---|---|
| `SLATE_SHELLY_PROVIDER_ID` | `"shelly"`, the provider id in a binding |
| `esp_err_t slate_shelly_init(void)` | registers the provider with the store and the action bus; call after `slate_state_init()` and `slate_action_init()`. `ESP_ERR_INVALID_STATE` on a second call, otherwise the first registration error or `ESP_OK` |
| `esp_err_t slate_shelly_start(void)` | starts the task and attaches to Wi-Fi; call after `slate_wifi_init()`. `ESP_ERR_INVALID_STATE` before init or when already started, `ESP_ERR_NO_MEM` when an allocation or the task fails, or the error from registering the Wi-Fi event handler |
| `esp_err_t slate_shelly_selftest(void)` | only with `SLATE_SHELLY_SELFTEST`; see [Tests](#tests) |

The provider exposes no route on the panel. Its callbacks are `subscribe()` (`slate_state_provider_t`) and `dispatch()` (`slate_action_provider_t`). `dispatch()` returns `ESP_ERR_INVALID_STATE` when the task never started, `ESP_ERR_INVALID_ARG` for any other action or a `set_power` without a boolean, and `ESP_ERR_NO_MEM` when the queue is full; any of these fails the action at once.

On the device it uses `GET /shelly`, `GET /rpc/Shelly.GetStatus`, `GET /status` and the action requests above, as `http://<host><path>` without credentials; since the host is used verbatim, a host written as `<address>:<port>` reaches another port.

## Configuration

There is no Kconfig option and no setting; the dashboard's bindings are the only input. The constants are compile-time `#define`s in `firmware/components/slate_shelly/slate_shelly.c`:

| Constant | Value | Is |
|---|---|---|
| `POLL_INTERVAL_MS` | 5000 | time from the end of one sweep to the start of the next |
| `POLL_HTTP_TIMEOUT_MS` | 2000 | timeout of a probe or status request |
| `COMMAND_HTTP_TIMEOUT_MS` | 2000 | timeout of an action request, inside the action bus's 3 s deadline |
| `BODY_MAX` | 4096 | largest response accepted, in bytes; a longer one fails to parse and the device counts as unreachable |
| `COMMAND_QUEUE_LEN` | 8 | queued actions before `dispatch()` refuses |
| `TASK_STACK`, `TASK_PRIORITY` | 6144, 4 | the `slate_shelly` task |

The build flag `-DSLATE_SHELLY_SELFTEST=1` compiles the self-test; how to build one is in the [testing guide](../guides/testing.md#firmware-self-tests).

## Failure modes

What the user sees for each status and for a never-read binding is in [shelly-user.md](shelly-user.md). The causes behind them:

| Symptom | Cause |
|---|---|
| tile keeps the `shelly:<resource>` placeholder | the id does not parse; the host never answered; the role is `voltage` or `temperature` on a generation 1 device; the channel or field is not in the device's answer |
| status `error` | bound, network up, every device has had a turn and none has ever answered |
| status `connecting` after a republish, every Shelly tile stale | the new dashboard names a host the adapter has not asked yet; it lasts until every device has had a turn |
| a tile reverts after a tap | the action failed with one of the results below, or no snapshot confirmed it within the bus's 3 s |
| a device's answer is ignored | non-200 status, a redirect, a body of 4096 bytes or more, or invalid JSON; all count as unreachable |
| a password-protected device never answers | requests carry no credentials |

Action results passed to `slate_action_result()`:

| Result | Cause |
|---|---|
| `unsupported_action` | the resource id does not parse or its role is not `switch`; capability validation normally stops this first |
| `not_bound` | the host is not in the adopted tables, as when a republish removed it between queueing and running |
| `unreachable` | the generation probe or the action request failed |
| `offline` | the network was down or nothing was bound when the command ran |

Log lines an operator acts on, by cause, with their level and tag:

- A dashboard id the adapter cannot use: WARN `slate_shelly` `ignoring unparseable resource id <id>`.
- A device that answered and stopped: WARN `slate_shelly` `<host> stopped answering`. A device that has never answered logs nothing from `slate_shelly`; the status `error` is the signal.
- The store refused a snapshot: WARN `slate_shelly` `publish <resource>: <esp_err>`.
- Startup failures: ERROR `slate` `Shelly provider degraded: <esp_err> — continuing` and `Shelly poller unavailable: <esp_err> — continuing` from `firmware/main/main.c`, and ERROR `slate_shelly` `semantic action dispatch unavailable: <esp_err>`.
- Action outcomes, from the action bus: WARN `slate_action` `shelly action <id> failed: <result>`, `action <id> on shelly:<resource> timed out` and `provider shelly unavailable: offline`; from the light tile when `dispatch()` refuses, WARN `slate_light` `shelly:<resource> <action> refused: <esp_err>`.

The INFO lines `<host> is generation <n>` and `<n> resources on <n> devices` show the probe and each adopted binding set.

## Tests

There are no host tests for this component. `slate_shelly_selftest()` in `firmware/components/slate_shelly/slate_shelly.c` runs at boot with `SLATE_SHELLY_SELFTEST`, after `slate_shelly_init()` and before the task starts, and needs no device or network. Its checks cover:

- `parse_resource()`: addresses and mDNS names, every role, channels 0 to 9, the longest host a 63-byte id can carry, and rejection of a missing role or channel, an unknown role, an empty host or role, a two-digit or non-numeric channel;
- `read_gen2()` and `read_gen1()` against fixture JSON: on/off, watts, volts, `tC`, zero watts read as a value, the roles generation 1 does not measure, and channels the device does not have;
- the store refusing a never-read sensor snapshot, which is why `publish_entry()` skips it;
- the handover: hosts deduplicated, a set the task never adopted replaced rather than queued, an unparseable id dropped without losing the rest, learned state carried across a republish without dropping to `connecting`, a new host making the status a question again, and an empty set releasing the tables.

CI does not compile this self-test; `SLATE_SHELLY_SELFTEST` is not in the `firmware (development)` job of `.github/workflows/ci.yml`. Nothing exercises the HTTP requests, the poll loop, the status transitions, command timing or the Wi-Fi handling except a panel on a network with real devices.

Invariants that apply, from [invariants.md](../invariants.md): **1** (a `power`, `voltage` or `temperature` resource advertises no action, so no action on it reaches `dispatch()`), **2** (`wifi_event()` fails pending Shelly actions at once through `slate_action_provider_unavailable()`), and **3** (a result reported after the 3 s deadline changes nothing, which is why the command timeout is 2 s).

## See also

- [shelly-user.md](shelly-user.md)
- [DESIGN.md §5.9](../DESIGN.md#59-shelly-provider): the reasoning.
- [The Shelly provider](../API.md#the-shelly-provider) and [Which Shelly devices can be bound](../CONFIGURATION.md#which-shelly-devices-can-be-bound): the formats.
- [providers-technical.md](providers-technical.md): the store and the action bus.
- [onkyo-technical.md](onkyo-technical.md): the other LAN provider, built on the same handover.
