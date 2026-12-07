# Onkyo: technical

`firmware/components/slate_onkyo` is the `onkyo` provider: one FreeRTOS task that holds a TCP connection open to each bound Onkyo or Integra receiver, speaks eISCP over it, publishes what the receiver pushes as normalized snapshots, and turns semantic actions into eISCP commands. Like `shelly`, its configuration is the set of resource ids the active dashboard binds. Why it is shaped this way (push instead of poll, a receiver as a `light`, volume one for one, the bounded connect, nothing published before the first answer) is [DESIGN.md §5.10](../DESIGN.md#510-onkyo-provider). The provider boundary, the state store and the action bus are [providers-technical.md](providers-technical.md).

## Data flow

**Registration.** `start_api()` in `firmware/main/main.c` calls `slate_onkyo_init()`, which creates `s_bind_lock`, registers a state provider `{ .id = "onkyo", .subscribe = subscribe }`, sets its status to `SLATE_PROVIDER_UNCONFIGURED` and registers `dispatch` with the action bus. `start_network()` calls `slate_onkyo_start()`, which creates the command queue `s_commands` (8 `command_t`), registers `wifi_event` for every `SLATE_WIFI_EVENT`, seeds `s_network_up` from `slate_wifi_status()` and creates the task `slate_onkyo` (`connection_task`, 5120-byte stack, priority 4). A failure unwinds the queue and the handler, so `dispatch` refuses rather than queueing for no one.

**Binding.** `subscribe()` runs on the UI task, parses each `onkyo` resource id with `parse_resource()`, deduplicates hosts into a `device_t` array (`fd = -1`) and creates one `entry_t` per resource, both in PSRAM. Unparseable ids are logged and dropped. The tables go into `s_pending_*` under `s_bind_lock`, held only for the pointer moves, replacing any set not yet adopted, and a `CMD_SWEEP` poke wakes the task.

**Adoption.** At the top of every loop pass `adopt_pending()` takes a pending set. For a host still bound it moves the whole `device_t` across: the open socket, the receive buffer, the backoff and the cached receiver state, so republishing a dashboard neither reconnects a receiver nor forgets what it said. Sockets of hosts no longer bound are closed. It then calls `publish_device()` for every device and `update_status()`.

**The loop.** `connection_task` repeats:

1. `adopt_pending()`.
2. Take one queued command without waiting. A `CMD_ACTION` runs through `run_command()` when the network is up, and is otherwise answered `offline`. After any queue item the loop starts again, so the queue is drained before sockets are served.
3. While the network is up, for each device: if it has no socket and no attempt in flight, its retry time has come and no command is waiting, `connect_device()`; if it has a socket and `REFRESH_INTERVAL_US` (60 s) has passed, send `PWRQSTN`, `MVLQSTN` and `SLIQSTN` again as a safety net against a lost push. A failed refresh send disconnects the device and republishes it.
4. `service_sockets()`: `select()` on every open socket for reading and on every attempt in flight for writing, for up to `SELECT_TIMEOUT_MS` (200 ms), or sleep that long if there is neither. An attempt that became writable goes to `connect_answered()`; one still unanswered at its deadline is given up with `did not answer in time`. Readable sockets are `recv()`'d into the device's `rx` buffer and `consume()`d; a change republishes the device. A read of 0 bytes or an error disconnects the device and republishes it.
5. `update_status()`.

The 200 ms select timeout is the latency a queued tap inherits, because a FreeRTOS queue cannot be part of the `select()`.

**Connecting.** `connect_device()` resolves the host with `getaddrinfo()` (IPv4, port 60128), creates a socket with 2 s send and receive timeouts, sets it non-blocking and calls `connect()`. If the connect is in progress it stores the socket as the device's attempt in flight (`connecting`, `pending_fd`) with a deadline `CONNECT_TIMEOUT_MS` (2000 ms) away and returns, so the task keeps serving the queue and the other receivers while it waits; `service_sockets()` collects the answer. `connect_answered()` checks `SO_ERROR`; `connect_finished()` restores blocking mode, makes the socket the connection, resets the backoff, logs `<host>: connected` and asks for everything at once: `PWRQSTN`, `MVLQSTN`, `AMTQSTN`, `SLIQSTN`. Name resolution still runs inline, which for an IP address is immediate and for a name can block; that is why step 3 skips connecting while a command is waiting. Every attempt sets `attempted` once it succeeds or fails, not while it is in flight, so a receiver answering its first connection reads `connecting` rather than `error`. `adopt_pending()` carries an attempt in flight with its device, and closes the attempts of hosts no longer bound.

**Disconnecting.** `disconnect()` logs the reason, closes the socket, empties `rx` and schedules the next attempt with exponential backoff: 2000 ms after the first failure, doubling, capped at `BACKOFF_MAX_MS` (30000 ms). A successful connect resets it. The cached state and `known` survive, so the device republishes as unavailable with its last values. `connect_finished()` clears `power_answered`, and `apply_message()` counts the first `PWR` answer on each connection as a change even when it repeats the cached value, so that answer republishes the device as available; without it a receiver that came back unchanged would stay dimmed.

**Reading frames.** `consume()` takes whole frames out of `rx` and leaves a partial frame for the next read. It resynchronises on the `ISCP` magic a byte at a time, skips past a frame whose header or data size exceeds `RX_MAX` (an `NRI` answer is kilobytes of XML) and empties a buffer that fills without yielding a frame. Each message is cut at `\r`, `\n` or `0x1A` and passed to `apply_message()`, which updates the cached `power`, `volume`, `muted` or `input` and sets `known`. Any other command is ignored.

**Publishing.** `publish_device()` publishes every entry of a device once `known` is true, with `available` true only while the device has a socket and has answered `PWR` on it (`power_answered`). Until then the cached power state is from before the reconnect, and a tap decides on it (`PWR00` or `PWR01`, and whether an input select switches the receiver on first), so every tile of the device stays unavailable; the receiver answers the `PWRQSTN` that `connect_finished()` sends first within milliseconds. Before the first answer nothing is published and the tiles keep the `provider:resource` placeholder. Because `known` is set by the first of the four answers, the first publication can carry defaults for the fields not answered yet (volume `0`, input `—`) for the few milliseconds until the rest arrive.

**Actions.** `dispatch()` checks the action and value type and queues a `command_t` without blocking. `run_command()` finds the device, refuses with `offline` if it has no socket, sends the eISCP command and reports `slate_action_result()`. Success means the socket took the frame; the receiver's own `PWR`, `MVL`, `AMT` or `SLI` answer is what confirms the tile ([DESIGN.md §5.3](../DESIGN.md#53-actions-and-optimistic-state)). Scene activations enter the bus's brief success phase on the acknowledgement.

**Wi-Fi.** `wifi_event()` sets `s_network_up`. On `SLATE_WIFI_EVENT_DISCONNECTED` it calls `slate_action_provider_unavailable("onkyo", "offline")` and, if anything is bound, sets `SLATE_PROVIDER_OFFLINE`, which stales every Onkyo resource. Sockets are not closed on the event: while the network is down the loop neither connects nor refreshes, and a socket that broke is noticed by `recv()` or the next send. When the station returns, a surviving connection carries on and a broken one is reconnected on its backoff schedule.

## Schema

The resource id grammar `<host>/<role>` and the role table are specified in [Which Onkyo roles can be bound](../CONFIGURATION.md#which-onkyo-roles-can-be-bound); the snapshots `GET /resources?provider=onkyo` returns are in [The Onkyo provider](../API.md#the-onkyo-provider). `parse_resource()` accepts a non-empty host of at most `SLATE_RESOURCE_ID_MAX` bytes, used verbatim, and a role of exactly `main`, `input`, `volume`, `mute` or `input:` followed by two hexadecimal digits, stored lowercase.

### eISCP frames

A frame is `ISCP`, a 4-byte big-endian header size, a 4-byte big-endian data size, a version byte and three reserved bytes, then the data: `!1`, a three-letter command, its parameter and a terminator. `send_command()` writes a 16-byte header, version 1, and terminates with `\r`; a frame that is not written whole disconnects the device. `consume()` reads the header size from the frame rather than assuming 16.

| Received | Updates | Parameter |
|---|---|---|
| `PWR` | `power` | `01` on, anything else off |
| `MVL` | `volume` | two hexadecimal digits, 0 to 255; a value that does not parse is ignored |
| `AMT` | `muted` | `01` muted, anything else not |
| `SLI` | `input` | the two-character selector, lowercased |

### State mapping

| Role | Snapshot `name` | Kind and state |
|---|---|---|
| `main` | `Receiver` | `light`: `on` from `power`; `brightness` is `volume` capped at 100; `color_temperature` absent; capabilities `toggle`, `set_power`, `set_brightness` (the store's default range 0 to 100) |
| `input` | `Source` | `sensor`, textual: the name `input_name()` gives the selector, else the selector code, else `—` before any `SLI` |
| `volume` | `Volume` | `sensor`, textual, category `sound`: `Muted` while muted, else `volume` in decimal |
| `input:<code>` | `input_name(<code>)`, else the code | `scene`, capability `activate` |
| `mute` | `Mute` | `scene`, capability `activate` |

`input_name()` holds the selector names the panel shows; the table is in [onkyo-user.md](onkyo-user.md).

### Action mapping

| Role and action | Sent |
|---|---|
| `main` `toggle` | `PWR00` if the cached `power` is on, else `PWR01` |
| `main` `set_power` | `PWR01` or `PWR00` |
| `main` `set_brightness` `n` | `n` clamped to 0 to 100; `PWR01` first if the receiver is off and `n` > 0; then `MVL` with `n` in two hexadecimal digits |
| `input:<code>` `activate` | `PWR01` first if the receiver is off; then `SLI<code>` |
| `mute` `activate` | `AMTTG` |

`input` and `volume` have no actions.

### Status

`update_status()`, in order: no entries is `unconfigured`; network down is `offline`; every device connected and `known` is `online`; any connected is `degraded`; any `known` is `offline`; every device `attempted` is `error`; otherwise `connecting`. What each means to a client is in [Providers and `GET /resources`](../API.md#providers-and-get-resources).

## Interfaces

`firmware/components/slate_onkyo/include/slate_onkyo.h`:

| Symbol | Does |
|---|---|
| `SLATE_ONKYO_PROVIDER_ID` | `"onkyo"` |
| `esp_err_t slate_onkyo_init(void)` | registers the provider; call after `slate_state_init()` and `slate_action_init()`. `ESP_ERR_INVALID_STATE` on a second call, otherwise the first registration error or `ESP_OK` |
| `esp_err_t slate_onkyo_start(void)` | starts the task and attaches to Wi-Fi; call after `slate_wifi_init()`. `ESP_ERR_INVALID_STATE` before init or when already started, `ESP_ERR_NO_MEM` when the queue or the task cannot be created, or the error from registering the Wi-Fi event handler |
| `esp_err_t slate_onkyo_selftest(void)` | only with `SLATE_ONKYO_SELFTEST`; see [Tests](#tests) |

The provider exposes no route on the panel. `dispatch()` accepts `toggle`, `activate`, `set_power` with a boolean and `set_brightness` with a number; it returns `ESP_ERR_INVALID_STATE` when the task never started, `ESP_ERR_INVALID_ARG` for anything else, and `ESP_ERR_NO_MEM` when the queue is full. Each receiver uses one TCP connection to port 60128 and one socket from lwIP's pool (`CONFIG_LWIP_MAX_SOCKETS`, 20 in `firmware/sdkconfig.defaults`, shared with the rest of the firmware).

## Configuration

There is no Kconfig option and no setting. The constants are `#define`s in `firmware/components/slate_onkyo/slate_onkyo.c`:

| Constant | Value | Is |
|---|---|---|
| `EISCP_PORT` | `"60128"` | the receiver's eISCP port |
| `SELECT_TIMEOUT_MS` | 200 | longest wait in `select()` before the queue is looked at again |
| `CONNECT_TIMEOUT_MS` | 2000 | bound on one connection attempt; also the socket send and receive timeouts |
| `BACKOFF_MIN_MS`, `BACKOFF_MAX_MS` | 2000, 30000 | first and largest delay before reconnecting |
| `REFRESH_INTERVAL_US` | 60 s | interval of the safety-net queries on an open connection |
| `RX_MAX` | 512 | receive buffer and largest frame accepted, in bytes |
| `COMMAND_QUEUE_LEN` | 8 | queued actions before `dispatch()` refuses |
| `TASK_STACK`, `TASK_PRIORITY` | 5120, 4 | the `slate_onkyo` task |

The build flag `-DSLATE_ONKYO_SELFTEST=1` compiles the self-test; see the [testing guide](../guides/testing.md#firmware-self-tests).

## Failure modes

What the user sees for each status is in [onkyo-user.md](onkyo-user.md). Disconnect reasons, each logged as WARN `slate_onkyo` `<host>: <reason>`:

| Reason | Cause |
|---|---|
| `cannot be resolved` | `getaddrinfo()` failed: a mistyped address or an mDNS name nobody answers |
| `no socket` | `socket()` failed, typically lwIP's socket pool exhausted |
| `did not answer in time` | the connection was not established within 2 s: nothing at that address, or a receiver not listening |
| the C library's text for the error, such as `Connection refused` | `connect()`, `select()`, `send()` or `recv()` failed with that error |
| `refused the connection` | `getsockopt(SO_ERROR)` itself failed after the connect |
| `closed the connection` | the receiver closed the socket |
| `accepted only part of a frame` | `send()` wrote part of a frame |
| `stopped accepting commands` | a refresh query could not be sent; it follows the line for the send error itself, and the backoff is doubled for both |

Action results passed to `slate_action_result()`:

| Result | Cause |
|---|---|
| `unsupported_action` | the resource id does not parse, or the role has no such action; capability validation normally stops this first |
| `not_bound` | the host is not in the adopted tables |
| `offline` | the network was down, or the receiver has no open connection |
| `unreachable` | the role supports the action but the send failed |

A send that fails inside `run_command()` disconnects the device and republishes it, so its tiles are dimmed at once even while other receivers keep the status `degraded`. A tap on a dimmed tile never reaches the provider: `slate_action_dispatch()` refuses a resource that is not `SLATE_PRESENT_OK` with `ESP_ERR_INVALID_STATE` before queueing it. Only a command already queued when the connection dropped reaches `run_command()`, and it is answered `offline`. The tiles take taps again once the receiver reconnects and answers.

Other log lines an operator acts on:

- WARN `slate_onkyo` `ignoring unparseable resource id <id>` and `publish <resource>: <esp_err>`.
- ERROR `slate` `Onkyo provider degraded: <esp_err> — continuing` and `Onkyo connection task unavailable: <esp_err> — continuing` from `firmware/main/main.c`; ERROR `slate_onkyo` `semantic action dispatch unavailable: <esp_err>`.
- From the action bus: WARN `slate_action` `onkyo action <id> failed: <result>`, `action <id> on onkyo:<resource> timed out` and `provider onkyo unavailable: offline`.

INFO `<host>: connected`, `<host>: no longer bound` and `<n> resources on <n> receivers` trace the connection and each adopted binding set.

## Tests

There are no host tests for this component. `slate_onkyo_selftest()` in `firmware/components/slate_onkyo/slate_onkyo.c` runs at boot with `SLATE_ONKYO_SELFTEST`, after `slate_onkyo_init()` and before the task starts. It needs no receiver; it opens one real socket so a `close()` can be observed. Its checks cover:

- `parse_resource()`: every role, an mDNS host, a selector normalised to lowercase, and rejection of a one-digit or non-hexadecimal selector, an unknown role, an empty host and a missing role;
- `input_name()` in either case, and a selector it does not name;
- `consume()` with byte buffers: one whole frame, the same frame split across two reads, rubbish ahead of a frame, and a frame too large to hold;
- `apply_message()`: `MVL` read as hexadecimal, a repeated value reporting no change, the first `PWR` on a new connection reporting one even when repeated while a repeated `MVL` does not, `AMT`, `SLI` normalised, and an unknown, truncated or valueless message ignored;
- the handover: one entry per receiver, a republish carrying the live socket and cached state without closing it, a dropped receiver's socket closed, and an empty set releasing the tables.

CI does not compile this self-test; `SLATE_ONKYO_SELFTEST` is not in the `firmware (development)` job of `.github/workflows/ci.yml`. Nothing covers `connect_device()`, the attempt in flight and its deadline, the backoff, the refresh, `service_sockets()`, `run_command()`, the status transitions or the Wi-Fi handling except a panel on a network with a real receiver.

Invariants that apply, from [invariants.md](../invariants.md): **1** (`input` and `volume` advertise no action and `main` no colour temperature, so such actions never reach `dispatch()`), **2** (`wifi_event()` fails pending Onkyo actions at once), **3** (a late or repeated result changes nothing).

## See also

- [onkyo-user.md](onkyo-user.md)
- [DESIGN.md §5.10](../DESIGN.md#510-onkyo-provider): the reasoning.
- [The Onkyo provider](../API.md#the-onkyo-provider) and [Which Onkyo roles can be bound](../CONFIGURATION.md#which-onkyo-roles-can-be-bound): the formats.
- [providers-technical.md](providers-technical.md): the store and the action bus.
- [shelly-technical.md](shelly-technical.md): the polling provider this one shares its handover with.
