# Firmware scenario harness

`firmware/tests/esp32tl/` executes Slate's application image with simulated network and peripheral interfaces. The firmware's HTTP handlers, action bus, LVGL rendering and storage execute in that image; the tests use public esp32tl APIs. This document owns the harness helpers and configuration. Commands and result artifacts are in the [user guide](firmware-testing-user.md).

## Data flow

The esp32tl pytest plugin provides a fresh `board` fixture for each case. In `slate_support.py`, `start()` declares a simulated access point, calls `provision()` to seed Slate's NVS settings, powers on the image, waits for DHCP and checks TCP port 80. `login()` obtains an administrator session through `/api/v1/session`; it does not bypass firmware authentication.

`panel_parts()` declares minimal register devices before power-on. `setup_lamp()` publishes a dashboard, posts a confirmed light state and attaches a direct-provider WebSocket consumer; the tile is 1×1 and the state `lamp_state()` unless `size` and `state` say otherwise. `tap()` supplies a GT911 point followed by a release report. The real touch driver and action bus handle it, and tests inspect commands, confirmed state and rendered tile pixels.

`esp32tl_watch_resets = true` enables the harness reset watcher before each test. A firmware-caused reset interrupts a condition wait with `UnexpectedReset`, including the boot reason and preceding console lines. Test-requested resets and power cycles remain allowed; an intentional firmware restart needs an explicit `board.watch_resets(allow=["ESP_RST_SW"])`. Fixed-duration `board.wait` calls report a reset at their end or an earlier harness turn. `no_firmware_panic` in `conftest.py` also checks console panic/assertion/abort output at teardown, including a panic that has not reset the chip.

## Interfaces

| Helper in `slate_support.py` | Purpose |
|---|---|
| `answer`, `ready`, `login` | Wait for complete HTTP responses, a listening server and an authenticated session |
| `open_request`, `trickle`, `assert_whole_refusal` | Send a request head on a raw TCP connection with only part of its declared body, send more of it one byte at a time, and require a refusal that arrived whole with `Connection: close` |
| `dashboard`, `put_config`, `publish` | Create dashboard input, return a PUT response, or require a successful 204 publication |
| `editor`, `send`, `next_type`, `messages_of_type` | Authenticate a WebSocket, send JSON, await a message type and inspect received messages |
| `lamp_state`, `post_state`, `resources` | Send direct-provider snapshots and read confirmed resource state |
| `panel_parts`, `setup_lamp`, `touch_report`, `tap`, `tile_pixels` | Declare panel registers, prepare a bound lamp and compare its rendered state |

HTTP and WebSocket payloads follow [API.md](../API.md); dashboard documents follow [CONFIGURATION.md](../CONFIGURATION.md). Action tests distinguish optimistic pixels from the confirmed resource value. Their waits reference `ACTION_TIMEOUT_US` and `ERROR_VISIBLE_US` in `firmware/components/slate_action/slate_action.c`.

## Configuration

| File | Values and reader |
|---|---|
| `requirements.txt` | Pins the host dependency to `esp32tl==0.10.0`; pip installs its pytest plugin and runtime tooling |
| `pytest.ini` | `esp32tl_app_path = ../..` resolves to `firmware`; `esp32tl_board_profile_path = boards/slate.toml`; `testpaths = .`; `addopts = -ra`; `esp32tl_watch_resets = true` rejects unexpected firmware resets during waits; `timeout = 120` is pytest's wall-time limit per test |
| `boards/slate.toml` | Profile `slate`, `chip = "esp32s3"`, 16 MiB flash, 8 MiB PSRAM; I2C bus `panel` uses SDA 8 and SCL 9 |
| `slate_support.py` | Test-owned Wi-Fi settings and optional PIN `1234`; PIN provisioning uses the store's v1 authentication record with a deterministic 16-byte salt and PBKDF2-HMAC-SHA256, 50,000 iterations |

The image is built with ESP-IDF 5.5.5 and the default development (`-Og`) configuration. This suite is verified with the esp32sim backend on macOS arm64. `seconds(...)` and `board.wait` use device time; pytest's timeout uses wall time. Neither pytest nor the harness helpers rebuild the image.

The register model is deliberately small:

- CH422G WR-SET at `0x24` and WR-IO at `0x38` use no register pointer; WR-IO starts at `0xff`. Tests observe EXIO2 for backlight state.
- GT911 at `0x5d` uses a two-byte pointer, product ID `911` at `0x8140` and configuration version `0x41` at `0x8047`.
- `touch_report()` arms the next status-register write before setting a report, then checks that the driver read that exact status before clearing it. A clear without a matching read means the report landed in the driver's read/clear gap: retry after 1 ms, at most five attempts. Each retry emits a Python warning log with the report status and attempt numbers. Each clear has a one-second device-time deadline. `tap()` submits a ready/one-point report at `0x814e`, holds for 0.15 s, submits `0x80` (ready, zero points) and waits 0.25 s. Report-consumption waits add to that duration. A zero ready bit alone would let the driver retain its cached points.

`tile_pixels()` reads an 800×480 RGB565 frame, passes it through `realign()`, and returns the bytes of rows 72–179 and columns 16–189 (`TILE_ROWS`, `TILE_COLUMNS`). That rectangle lies inside the light tile at grid position (0, 0), away from the bar, its clock and the 2-pixel outline that a pending or failed action draws outside the tile. Comparing those bytes checks relative state changes and reverts, not a physical-panel golden image. `realign()` undoes the frame rotation esp32sim can introduce (see [Failure modes](#failure-modes)). The bar's last row is one colour, and the two rows below it are one other colour, the background. Within `REALIGN_LIMIT` (6400 bytes) either way there is exactly one offset at which that edge falls on row 56 (`BAR_EDGE_ROW`) and the same background fills rows 200–201 (`GAP_ROW`), the gap under the tile. The helper rotates the frame back by that offset. The gap rows rule out a false edge between the frame's last row and the top of the bar, which a rotation of 52 to 60 rows would otherwise bring into the window. If there is no such offset, or more than one, it raises an `AssertionError` that names #215. Address latching, electrical reset, interrupts, multitouch and gestures are not modeled.

## Failure modes

- `UnexpectedReset` identifies an unallowed firmware reset during a wait. `Firmware crashed:` identifies console panic/assertion/abort output at teardown, even if a scenario recovered. The reset watcher also checks for an unreported reset at fixture teardown.
- Missing responses or console transitions fail at their device-time deadline. A teardown guard may then identify a firmware crash that caused the earlier symptom.
- `ws.closed` expects a WebSocket close frame. Revocation terminates the TCP session, so its test waits on `ws.connection.closed`. The distinction is intentional.
- esp32sim's RGB panel has no blanking interval: it makes a frame out of every 768,000 bytes the LCD DMA delivers, and it raises VSYNC as the last byte goes out. The bounce-buffer EOF that ends a frame can then arrive after VSYNC. ESP-IDF's RGB driver then counts 47 EOFs instead of 48 and restarts the DMA. On the board, VSYNC_END follows the last active line by the 16-line front porch and the 4-line pulse, about 1 ms at 16 MHz, so that EOF should not be late. This follows from ESP-IDF's code and Slate's timings. TODO(mateuszsikora): confirm on a panel that the driver's restart count stays at zero. In esp32sim the restart lands mid-stream, so every later frame is rotated by some bytes. An odd count scrambles the pixel values, and esp32sim never realigns the frame. A frame-by-frame comparison then fails, or passes for the wrong reason, for the rest of the boot. Whether it happens depends on the image's cycle counts, not on the scenario (#215). `tile_pixels()` undoes the rotation with `realign()`; a new pixel comparison should read the frame through it too.
- A stale binary can test old firmware successfully. Rebuild after changes; a passing run alone does not establish that the source under review was in the image.

## Tests

| File under `firmware/tests/esp32tl/` | Coverage |
|---|---|
| `test_actions.py` | Touch → action → confirmation; refusal, absent reply, ACK without state, repeated pending taps, consumer disconnect, first-touch wake, and a 2×1 light that toggles from its icon with the brightness unknown, at 0 or at 80, but not from a tap on its slider's track away from the knob |
| `test_configuration.py` | Refused schema/overlap/duplicate IDs preserve configuration across reset; edit preview, explicit exit, expiry and persistence across power cycle |
| `test_connectivity.py` | Boot-log replay and three status frames; WS authentication and ping/pong; Wi-Fi outage/recovery |
| `test_dashboard.py` | Panel initialization, publication, screenshot and missing-panel negative control |
| `test_device_api.py` | HTTP authentication, validation, boot persistence and PIN lockout, with and without a PIN sent during it; a refusal reaches a client that sent up to 1024 bytes of body; a large body that stalls after its first byte does not delay the next request, a trickled small one delays it by a second at most, and one that never starts by the server's own 5 s; a PIN body trickled byte by byte gets `400 truncated` and holds the next request 6 s at most, a dashboard 30 s at most with `400 invalid_json`; a PIN body and a dashboard sent in pieces within those limits are accepted, and the connection then gives its next body the server's own 5 s to start |
| `test_integrations.py` | HA rejects credentials without persisting them; a stored connection is erased by `DELETE /ha`, which answers after the reload; a `DELETE /ha` behind a full configuration queue is refused with `ha_busy` and erases nothing |
| `test_provider_contract.py` | Invalid snapshots preserve state; exclusive consumer, key scope/redaction and revocation; a station drop releases the consumer so a new session can attach |
| `test_setup_ap.py` | Setup AP permits provisioning information but denies administrative status and sessions; the setup card follows each failed submission; a `POST /wifi` form trickled byte by byte gets `400 truncated` and holds the next request 6 s at most |

The long-lived WebSocket, edit-expiry and screen-sleep cases require the [WebSocket task budget](../API.md#websocket-task-budget). They reproduced the stack overflow with the earlier smaller stack. The suite is local-only and measures scenarios, not source line or branch coverage. Successful HA subscription/event flows, other integration protocols, OTA rollback and physical resource margins are not covered.

## See also

- [Run firmware scenarios](firmware-testing-user.md).
- [All test suites and hardware self-tests](../guides/testing.md).
- [Documentation ownership](README.md#ownership-map).
