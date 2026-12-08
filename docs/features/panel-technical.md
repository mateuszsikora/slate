# Panel: technical

How the panel boots, draws, takes touch, drives its backlight and keeps time. The code is `firmware/main/main.c` (`app_main`, the boot order), `firmware/components/slate_display` (the RGB panel, the LVGL task, the backlight), `slate_touch` (the GT911), `slate_ch422g` (the I/O expander both of them use), `slate_time` (SNTP and the time zone), and the generated zone tables `tools/tz/generate.sh` writes into `slate_time` and `editor/src/generated/timezones.ts`. The reasoning behind the stack and the memory layout is [DESIGN.md §6](../DESIGN.md#6-firmware); what the user sees is [panel-user.md](panel-user.md).

## Data flow

### Boot order

`app_main` brings up every component in a fixed order. **No initialiser is fatal**: each failure is logged and the boot continues, because DESIGN.md §9 allows no state in which a powered panel is unreachable, and aborting would reboot into the same failure until someone plugs in a cable. The one `ESP_ERROR_CHECK` left is the registration of `network_event` in `start_network()`.

| # | Step | Why here |
|---|---|---|
| 1 | `configure_json_allocator()` | installs cJSON hooks that prefer PSRAM (`heap_caps_malloc_prefer`, internal RAM as fallback). A large Home Assistant catalog is thousands of small nodes, and with ESP-IDF's 16 KiB external-memory threshold they would exhaust internal RAM while PSRAM sits free. The hooks are process-global, so they go in before any component uses cJSON or starts a task |
| 2 | `slate_ws_capture_init()` | the retained log ring starts before the boot report, so the boot itself is captured. It uses static storage, so it is safe before the store |
| 3 | `slate_store_init()` | NVS and LittleFS. Everything after reads from it |
| 4 | the boot report | device name, boot count and reset reason; the device token's fingerprint (never the token); LittleFS usage and whether a configuration exists; a storage reset; `slate_coredump_report()`; whether Home Assistant is configured; free internal and PSRAM heap. None of it needs a network, so it survives a boot that cannot serve anything |
| 5 | `provision_setup_ap()` | writes the build-time `SLATE_SETUP_AP_PASSWORD`, when one was given, before the setup access point can need it |
| 6 | `slate_state_init()` | the provider-neutral state store, before anything registers a provider or binds a configuration. It allocates only its lock here; the configuration sizes it later |
| 7 | `slate_action_init()` | the action bus observes provider publications, so it follows the state store and precedes the adapters registering in `start_api()` |
| 8 | `start_display()` | `slate_display_set_first_frame_level(slate_brightness_boot_level())`, then `slate_display_init()`. The level is pushed down before the panel comes up because the first frame lights the glass long before the configuration is read or SNTP answers (#183). The display precedes the radio so that the LVGL task and its queue exist when `slate_wifi` starts posting the state changes later screens consume |
| 9 | `start_brightness()` | `slate_brightness_init()`, a consumer of the display; it registers the touch press observer |
| 10 | `start_api()` | the HTTP server, then on it: `slate_ws_init`, `slate_control_api_init`, `slate_integrations_init`, the providers' `slate_direct_init`, `slate_ha_init`, `slate_shelly_init`, `slate_tuya_init`, `slate_onkyo_init`, then `slate_ota_init`, `slate_update_init` (each followed by its own self-test when `SLATE_OTA_SELFTEST` or `SLATE_UPDATE_SELFTEST` is defined), `slate_coredump_init`, `slate_setup_init` and `slate_editor_init`. Providers register before the self-tests that read the provider table. The setup routes come before the station, because the event that raises the access point is posted once, within milliseconds of the station finding no credentials, and a subscriber that arrives later leaves a factory-fresh panel with no way in. The editor comes after the setup page so that a boot that fails halfway leaves the page that puts the panel on a network |
| 11 | `start_ui()` | `slate_ui_init()` restores the stored dashboard, which applies its time zone through `slate_time_set_timezone()`; then `slate_config_api_init()`, which composes the parser, the runtime, the store and the WebSocket and so needs all four |
| 12 | `start_network()` | creates the default event loop (accepting one that already exists), registers `network_event`, then `slate_time_init()` **before** `slate_wifi_init()`, so the time zone lock exists before the API can accept a configuration on a live interface. After the station: `slate_direct_start`, `slate_shelly_start`, `slate_onkyo_start`, `slate_tuya_start` (each tied to the station's lifecycle), `slate_mdns_init` (needs the event loop and the interfaces), `slate_ha_start`, and a log line with the free internal DMA-capable memory, the budget the setup access point's second interface comes out of |
| 13 | self-tests | `SLATE_TIME_SELFTEST`, `SLATE_BRIGHTNESS_SELFTEST`, `SLATE_DISPLAY_SELFTEST`, then `SLATE_COREDUMP_SELFTEST`, which must panic before the health check is armed: the health task runs at a higher priority than `app_main` and would otherwise mark the image valid first |
| 14 | `slate_ota_start_boot_health()` | called whatever the earlier steps returned: a pending image whose HTTP server or radio failed is exactly the one the 60-second health deadline must reject ([updates-technical.md](updates-technical.md)) |
| 15 | `SLATE_UI_SELFTEST` | last, after a 3 s delay, because its 500 rebuild cycles outlast the OTA health budget |

Two early exits skip whole groups. When `slate_api_init()` fails, `start_api()` returns at once and nothing in row 10 after it registers, the setup routes and the editor included. When `slate_wifi_init()` fails, `start_network()` returns and the provider starts, mDNS and `slate_ha_start()` are skipped. `slate_ui_init()` refuses with `ESP_ERR_INVALID_STATE` when the display did not come up, which leaves no UI runtime on a headless boot.

`network_event()` logs the four `SLATE_WIFI_EVENT`s and calls `slate_ui_network_connected()` on `SLATE_WIFI_EVENT_CONNECTED`. It is kept because it is the one log where an address arriving and the access point going away appear in the order they happened; `slate_setup` acts on the same events.

### The display and its task

`slate_display_init()` creates the work queue (16 entries) and the task `slate_lvgl` (12 288 B stack, priority 4, pinned to core 1), then waits up to 10 s for it to report. The task is the only one allowed to call LVGL ([DESIGN.md §6.1](../DESIGN.md#61-stack)); every other component crosses into it with `slate_display_post()`.

On the task, `panel_init()` brings up:

1. The I²C master bus `I2C_NUM_0` on SDA GPIO8 and SCL GPIO9 (internal pull-ups, glitch filter 7). `slate_display` owns the bus and lends it, with the expander, to `slate_touch`.
2. The CH422G (`expander_init()`): EXIO2, the backlight enable, low so the glass stays dark; EXIO3, the panel reset, low for 20 ms and then high; 50 ms settle.
3. With `CONFIG_SLATE_BACKLIGHT_PWM`, the LEDC channel (`backlight_pwm_init()`, below).
4. The RGB panel through `esp_lcd_new_rgb_panel()`: 800×480, RGB565 on 16 data lines, 16 MHz pixel clock sampled on the falling edge, HSYNC pulse 4 / back porch 8 / front porch 8, VSYNC 4 / 16 / 16, **two framebuffers in PSRAM**, a bounce buffer of 10 lines (8 000 px) in internal RAM, 64-byte DMA bursts. HSYNC is GPIO46, VSYNC GPIO3, DE GPIO5, PCLK GPIO7; the data lines are `SLATE_DATA_GPIOS` in `slate_display.c`. The panel has no display-enable GPIO; the enable is EXIO2. `on_vsync` is registered as the VSYNC callback.

`lvgl_display_init()` then allocates LVGL's 2 MiB heap (`LV_MEM_SIZE`) from PSRAM **before** `lv_init()`, so a failed reservation degrades to headless instead of aborting inside LVGL's allocator. LVGL reaches that block through `slate_display_lvgl_pool_alloc()`, which `firmware/CMakeLists.txt` installs build-wide as `CONFIG_LV_MEM_POOL_ALLOC`, because the call site is compiled inside the managed LVGL component. The LVGL display renders in `LV_DISPLAY_RENDER_MODE_DIRECT` straight into the panel's two framebuffers, so no internal draw buffer exists ([DESIGN.md §6.2](../DESIGN.md#62-memory-budget)). Ticks come from `esp_timer`.

If either step fails, `display_resources_deinit()` releases everything in reverse (backlight off, LEDC stopped, VSYNC callback removed before LVGL goes, `lv_deinit()`, the pool, the panel, the expander, the bus), the task deletes itself and `slate_display_init()` returns the error. On success the task calls `slate_touch_init()` (a touch failure is logged and the panel continues without input), signals `app_main`, and `slate_display_init()` posts `build_test_pattern` through the same queue every later UI rebuild uses.

The task loop, every pass: `lv_timer_handler()`; wait for one queued work item for the returned delay, clamped to 1–10 ms; run it; apply a pending setup hide; `service_flush_gate()`; log the measured VSYNC period once (after 8 VSYNCs: `VSYNC period … us (… Hz), expected about 26441 us`); refresh the LVGL heap snapshot every 15 s for `slate_display_heap_metrics()`.

### While an application image is written

Writing flash turns the cache off on both cores, and the core that is not writing spins in `ipc1` or `ipc0` until the write is done. `slate_lvgl` is the only busy task pinned to core 1, so at priority 4 it took whatever the writer left of that core, and `IDLE1` could go long enough without running to trip the task watchdog's 5 s (`CONFIG_ESP_TASK_WDT_TIMEOUT_S`; #195).

`slate_display_flash_write_begin()` and `slate_display_flash_write_end()` bracket a writer. While at least one is open, `slate_lvgl` runs at `tskIDLE_PRIORITY`, sharing core 1 with `IDLE1` tick by tick; the last end restores priority 4. The count and the priority change sit under one mutex, created in `slate_display_init()` and never freed, so two overlapping writers cannot leave the task at the wrong priority. Before `slate_display_init()`, or when the task never started, both calls do nothing. The callers are `upload_handler()` in `slate_ota` and the install job in `slate_update` ([updates-technical.md](updates-technical.md#development-ota)).

Measured on the panel for #195, with the upload's own calls (`esp_ota_begin()` for 1 940 784 B, then 4 KB `esp_ota_write()`s from PSRAM, back to back, about 12.5 s in all) and with no network:

| Screen during the write | Priority 4 | Idle priority |
|---|---|---|
| redrawn in full on every pass: longest `IDLE1` gap | 1.3–2.9 s | 0.34–0.62 s |
| redrawn in full: one pass (without a write: 44 ms on average, 101 ms at most) | 1.3–2.9 s | up to 4.8 s |
| static: longest `IDLE1` gap | 1.6–1.8 s | 0.37–0.41 s |

In every run the writer's spinning took 59–72 % of core 1 through `ipc1`, and the write took as long at either priority (about 9.8 s after the erase). A real upload also has the network's tasks on the cores, which is how the gap in #195 reached 5 s. Two alternatives measured worse or hide the fault: a sleep of 20 or 50 ms between passes left `IDLE1` going up to 3.5 s without running, because the time is spent inside one pass. A longer watchdog timeout would only stop the warning.

### The flush gate

One rendered frame per panel scan, without blocking the task:

- `flush_cb` completes at once for any area that is not the last of the frame. For the last, `esp_lcd_panel_draw_bitmap()` selects the new framebuffer, and only then is `s_flush_pending` armed, so a VSYNC raised before the panel had this frame cannot release LVGL.
- `refresh_timer_cb` replaces the callback of LVGL's refresh timer. While a flush is pending it returns without rendering, because LVGL would otherwise busy-wait on `disp->flushing` at the top of the next flush; otherwise it calls `lv_anim_refr_now()` and `lv_display_refr_timer()`.
- `on_vsync` (in IRAM) keeps a smoothed VSYNC period and, when a flush is pending, clears it, sets `s_frame_presented` and calls `lv_display_flush_ready()`.
- `service_flush_gate()` on the task makes the refresh timer ready the moment a frame is presented, which locks rendering to the scan, and calls `backlight_enable_first_frame()`, which the ISR cannot because it takes the expander mutex and talks I²C. A flush still pending after 100 ms is completed by force with `VSYNC timeout after framebuffer switch`.

`backlight_enable_first_frame()` lights the panel at the first-frame level, or at 100 % while a setup presentation is up, and latches only once the write succeeded: a lost I²C arbitration is retried on every frame and logged once.

### Presentations other than the dashboard

`slate_display` draws four things itself, each on the LVGL task:

- **The bring-up test pattern** (`build_test_pattern`, `build_touch_pattern`): colour and greyscale swatches from `slate_diagnostic_palette()`, a 20 px grid with a centre cross, one-pixel rails on the four edges, a label, a marker animated across the bottom row to expose frame skipping, four 60 px corner targets, a `BACKLIGHT OFF` tile and a touch readout. Every rectangle is non-clickable and the screen hit-tests presses itself against each widget's own coordinates, so a target cannot be drawn in one place and touchable in another. The tile sets the level to 0 and arms a one-shot 5 s LVGL timer to turn it back on; the screen's handler would also turn it on at the next press. `slate_brightness` gets there first, unless its own target is 0: its task sees the level differ from the target within `BRIGHTNESS_CHECK_PERIOD_MS` (1 s) and restores it, and a press while the level is 0 is consumed by its press observer (`touch_decision()`) and wakes that task, so LVGL never delivers the press to the pattern. The timer still fires and logs `backlight restored by the safety timer rather than by a touch`. The pattern stays until `slate_ui` loads a screen over it, normally moments after boot (row 11 of the boot order).
- **The setup card and the recovery banner** (`slate_display_setup_show()`, `slate_display_setup_hide()`), for `slate_setup`; when they appear is [setup-technical.md](setup-technical.md). The request is copied, and the copy zeroed after use, so the passphrase never waits on another task's stack. The card is full-screen with a 248 px Wi-Fi QR (`WIFI:T:WPA;S:…;P:…;;` or `WIFI:T:nopass;S:…;;`, with `\;,":` escaped); the banner is 164 px high over the current screen with a 116 px QR. The card's join row is held to one line (`setup_label_one_line()`) so a 32-byte SSID ends in an ellipsis rather than covering the passphrase. Showing either sets `s_setup_presentation_active` and turns the backlight on. A hide is desired state, an atomic flag the task applies after queued work, so a full queue cannot leave a recovery card over a dashboard.
- **The factory reset card** (`slate_display_factory_reset_show()`), for `slate_control_api`'s `POST /factory_reset` and the ten-second hold. It removes any setup presentation and identify flash, covers the screen, sets `s_setup_presentation_active` so nothing can dim it before the reboot, and turns the backlight on.
- **The identify flash** (`slate_display_identify()`), for `POST /identify`: an overlay in `slate_theme_default()`'s accent, whatever theme the dashboard uses, on `lv_layer_top()` alternating 80 % and transparent in six 180 ms phases. A second call restarts it.

### Backlight

There are two variants ([DESIGN.md §16](../DESIGN.md#16-open-questions)). `slate_display_backlight_mode()` answers `SLATE_DISPLAY_BACKLIGHT_PWM` only when `CONFIG_SLATE_BACKLIGHT_PWM` is set **and** the LEDC channel came up; otherwise `SLATE_DISPLAY_BACKLIGHT_ON_OFF`. The board modification cannot be detected, so it arrives as configuration.

`slate_display_brightness_set(percent)` is the one entry point; `slate_display_backlight_set(on)` is `brightness_set(on ? 100 : 0)`. It refuses above 100 (`ESP_ERR_INVALID_ARG`), before the expander exists, and below 100 while a setup or factory reset presentation is up (both `ESP_ERR_INVALID_STATE`). The level it records, and `slate_display_brightness_level()` reports, is what the hardware produces: the requested percentage on PWM, 0 or 100 on the expander. It is recorded only when the write succeeded.

`backlight_apply()`:

- **On/off:** EXIO2 high for any non-zero percentage, low for 0.
- **PWM:** EXIO2 stays the enable. It is asserted before a non-zero duty and released after a zero one, and released even when the zero-duty write failed, so a transient error cannot leave the panel lit at night; the error is still returned. `backlight_pwm_duty()` maps 0 to duty 0, 100 to full duty, and 1–99 linearly from `CONFIG_SLATE_BACKLIGHT_PWM_MIN_PERCENT` of full duty up to full, so brightness 1 is the dimmest light the backlight produces. The channel is LEDC low-speed timer 0, channel 0, 10-bit duty, `LEDC_AUTO_CLK`.

`backlight_pwm_init()` refuses, with an error line and on/off operation, a GPIO that cannot drive an output and every pin the board already uses (`backlight_pwm_pin_owner()`): the 16 RGB data lines, HSYNC, VSYNC, DE and PCLK, the I²C pair, the touch interrupt GPIO4, GPIO26–37 (the module's flash and octal PSRAM, where the framebuffers live) and GPIO19/20 (the USB Serial/JTAG pads). This check is all that stands in the way: ESP-IDF's output mask allows these pins and `ledc_channel_config()` connects a reserved pin and returns `ESP_OK`. GPIO43/44 (UART0) is accepted with a warning that the console goes with it.

### Touch

`slate_touch_init()` runs on the LVGL task, after the display exists, and reads the resolution from LVGL's default display rather than declaring it again. Then:

1. `reset_controller()`: the GT911 latches its I²C address from the interrupt line when reset is released, and the driver can only run that sequence when reset is a SoC pin. Here reset is CH422G EXIO1, so the component does it: GPIO4 as an output driven low, EXIO1 low for 11 ms, then high, 6 ms, then 50 ms for the controller's own start-up. Low selects `ESP_LCD_TOUCH_IO_I2C_GT911_ADDRESS` (0x5D).
2. `attach_controller()`: an `esp_lcd` v2 I²C panel IO on the shared bus at 400 kHz with a 10 ms transaction timeout, and `esp_lcd_touch_new_i2c_gt911()` with the panel's size, GPIO4 as the interrupt (the driver turns it back into an input), no reset pin, and no axis swap or mirroring.
3. An LVGL pointer input device whose read timer runs every 10 ms (`SLATE_TOUCH_READ_PERIOD_MS`).

Any failure releases what was taken, the interrupt pin included, and the panel continues without input.

There is no calibration. `indev_read_cb` reads one point and hands it to LVGL as the controller reports it; a coordinate outside the panel is clamped to the last row or column and counted as a fault. A failed read reports a release. Faults are logged once per 10 s with a running count.

Two observers sit between the controller and LVGL:

- **Press observer** (`slate_touch_set_press_observer()`), registered by `slate_brightness`. It is asked once, at the first sample of a press. When it returns true the press is consumed: LVGL sees the finger as released until it lifts, so a press that wakes a dark screen does not also operate the tile under it. Only a real zero-point sample ends the block; a failed read does not.
- **Hold observer** (`slate_touch_set_hold_observer()`), registered by `slate_control_api` with 10 000 ms. The hold is timed from the first sample of the press, and starts again (`no sample for <n> ms; the hold starts again`) when two samples of it are more than 1 s apart (`SLATE_TOUCH_HOLD_MAX_GAP_US`): a lifted finger between two samples is invisible, so separate taps on a slow LVGL task would otherwise add up to a hold. Samples normally arrive every 10 ms, later by one frame's drawing or one queued job; during a flash write one pass can take seconds ([While an application image is written](#while-an-application-image-is-written)), and a hold then keeps starting again. When one uninterrupted press reaches the duration, the press is consumed through its release and the observer is called once, on the LVGL task. `slate_control_api` hands the work to its `slate_reset` task, which switches the UI to edit mode so the lifted finger cannot become a provider action, shows the factory reset card, erases the store and reboots ([API.md](../API.md#device-controls)).

Each press and release is logged with its coordinates; a release also logs its duration and sample rate.

### The CH422G

The CH422G selects its registers by I²C address rather than by a data byte, which is why the board has its own small driver on the current I²C master API. `slate_ch422g_new()` adds two devices on the borrowed bus, WR-SET at 0x24 and WR-IO at 0x38 (400 kHz, 10 ms timeout), enables the eight push-pull outputs and drives them all high, the chip's reset state. `slate_ch422g_set_level()` updates a cached output byte under a mutex and writes it only when it changed, so the display (EXIO2, EXIO3) and touch (EXIO1) never overwrite each other's pins. EXIO0 and EXIO4–7 are unused.

### Time

`slate_time_init()` creates the zone lock, re-applies the zone already in force (UTC, or whatever `slate_ui` set from the stored dashboard during step 11), and initialises SNTP with `start = false`: a panel on its setup access point has no route to a time server ([DESIGN.md §9.4](../DESIGN.md#94-when-the-network-goes-away-later)). The router's NTP server from DHCP takes slot 0 and `pool.ntp.org` slot 1, renewed on every `IP_EVENT_STA_GOT_IP`. `on_station_up()`, subscribed to `SLATE_WIFI_EVENT_CONNECTED`, calls `esp_netif_sntp_start()` on **every** association, so a panel back from a router outage asks at once instead of at the end of a backed-off interval. If the station associated before the subscription, `slate_time_init()` starts SNTP itself.

`on_sync` sets the synced flag and logs the local time. Nothing clears the flag; it means "set from the network since boot". `slate_time_synced()` has two required callers: `slate_ui`'s system bar shows `--:--` while it is false, and `slate_brightness`'s night schedule does not act.

The time zone comes only from the dashboard's `settings.timezone` ([CONFIGURATION.md](../CONFIGURATION.md#settings)). `slate_ui` calls `slate_time_set_timezone()` with it, or with `SLATE_TIME_DEFAULT_ZONE` (`"UTC"`) when it is absent, on every activation. The name is binary-searched in the generated table; a known one is applied with `setenv("TZ", posix)` and `tzset()` under the lock, and an unknown one leaves the previous zone in force. It is not stored anywhere else: a copy in NVS would be a second source of truth that disagrees as soon as a dashboard is imported. `slate_time_localtime()` takes the same lock, so neither the clock nor the schedule can read newlib's process-wide TZ state while it is replaced.

### The zone tables

The device carries no zone database. The configuration names an IANA zone, newlib takes a POSIX TZ rule, and `tools/tz/generate.sh` maps one to the other from the host's zoneinfo: every TZif file of version 2 or later ends with the POSIX rule currently in force, which is the projection into the future the device needs. It writes both `firmware/components/slate_time/slate_time_zones.inc` and `editor/src/generated/timezones.ts`, sorted, with the tzdata version in their headers. Both are committed, unlike the fonts: about 600 readable lines a reviewer can diff, and a machine without tzdata can still build. Regenerating is a deliberate act whose diff shows which zones changed their rules. The command is in [development.md](../guides/development.md#generated-inputs); the current tables are tzdata 2026c, 599 zones.

## Schema

`slate_time_zones.inc` is the body of `static const zone_t ZONES[]` in `slate_time.c`, one row per zone:

```c
{"Europe/Warsaw", "CET-1CEST,M3.5.0,M10.5.0/3"},
```

The rows are sorted by name in byte order, because `posix_for()` binary-searches them: an unsorted row still compiles and is never found. The `right/` and `posix/` subtrees of zoneinfo are skipped; every other TZif v2+ file with a footer becomes a row, so the list includes aliases (`US/Pacific`, `Zulu`) and `posixrules`. `SLATE_TIME_ZONE_MAX_LEN` (40) bounds a name; the longest in the table is `America/Argentina/ComodRivadavia`.

`timezones.ts` exports the same names in the same order: `export const TIMEZONES = [ … ] as const`. The editor's `SettingsDialog` offers them, and `withTimezone()` in `editor/src/lib/settings.ts` changes `settings.timezone` alone, deleting it for the firmware default.

## Interfaces

`slate_display.h`:

| Function | Contract |
|---|---|
| `slate_display_init(void)` | call once, before anything posts display work. `ESP_ERR_INVALID_STATE` on a second call, `ESP_ERR_NO_MEM` when the queue or task cannot be created, `ESP_ERR_TIMEOUT` after 10 s, otherwise the bring-up's own error |
| `slate_display_post(fn, ctx, timeout_ms)` | run `fn(ctx)` on the LVGL task. `ctx` is borrowed. `fn` must not block or post. `0` is non-blocking; a full queue is `ESP_ERR_TIMEOUT`; before a successful init, `ESP_ERR_INVALID_STATE` |
| `slate_display_setup_show(setup)`, `slate_display_setup_hide(void)` | the setup card or banner (`slate_display_setup_t`: `banner`, `network`, `address`, `passphrase`, `message`). Show refuses an empty network, address or message with `ESP_ERR_INVALID_ARG` |
| `slate_display_identify(void)`, `slate_display_factory_reset_show(void)` | queue the identify flash or the factory reset card, waiting up to 100 ms for the queue |
| `slate_display_set_first_frame_level(percent)` | before `slate_display_init()` only. 1–100; 0 and above 100 are refused with a warning and the previous level kept. The default is 100 |
| `slate_display_brightness_set(percent)`, `slate_display_backlight_set(on)` | safe from any task; described under [Backlight](#backlight) |
| `slate_display_brightness_level(void)`, `slate_display_backlight_is_on(void)`, `slate_display_backlight_mode(void)` | the level the hardware is producing, whether it is above 0, and the live variant |
| `slate_display_ready(void)`, `slate_display_setup_active(void)` | whether bring-up succeeded; whether a setup, recovery or factory reset presentation is up |
| `slate_display_flash_write_begin(void)`, `slate_display_flash_write_end(void)` | bracket an application-image write; counted, safe from any task, no-ops before `slate_display_init()`. Described under [While an application image is written](#while-an-application-image-is-written) |
| `slate_display_heap_metrics(out)` | the LVGL heap snapshot taken on the task (`available` is false before bring-up), read by `GET /status` ([API.md](../API.md#get-status)) and the WebSocket `status` frame ([API.md](../API.md#websocket)) |

`slate_touch.h`: `slate_touch_init(i2c_bus, expander)` (LVGL task only; both arguments borrowed), `slate_touch_ready(void)`, `slate_touch_set_press_observer(observer, ctx)` and `slate_touch_set_hold_observer(duration_ms, observer, ctx)`. The setters are safe from any task, valid before or without a controller, and take `NULL` to clear; a hold needs a non-zero duration, and clearing one needs `0` and a `NULL` context.

`slate_ch422g.h`: `slate_ch422g_new(bus, &handle)`, `slate_ch422g_set_level(handle, pin_mask, high)` with `SLATE_CH422G_PIN(n)` for EXIO*n*, and `slate_ch422g_del(handle)`. `set_level` returns `ESP_ERR_TIMEOUT` when the mutex is not free within 100 ms.

`slate_time.h`: `slate_time_init(void)`, `slate_time_set_timezone(iana)` (`ESP_ERR_INVALID_ARG` for `NULL` or empty, `ESP_ERR_NOT_FOUND` for a name not in the table, `ESP_ERR_NO_MEM` when `setenv` fails), `slate_time_timezone(void)` (never `NULL`), `slate_time_synced(void)` and `slate_time_localtime(value, out)`.

`tools/tz/generate.sh [zoneinfo-directory]` reads `/usr/share/zoneinfo` by default and prints `<n> zones from tzdata <version> -> <firmware path>, <editor path>`.

## Configuration

Kconfig, in `firmware/components/slate_display/Kconfig` (**Component config → Slate display**). Each is read by `slate_display.c`; what an installer does with them is in [backlight-dimming.md](../guides/backlight-dimming.md#building-the-firmware-for-it), and the build variant that turns them on is in [development.md](../guides/development.md#building-the-firmware).

| Option | Default | Range | Effect |
|---|---|---|---|
| `CONFIG_SLATE_BACKLIGHT_PWM` | `n` | | adds the LEDC channel; EXIO2 stays the enable |
| `CONFIG_SLATE_BACKLIGHT_PWM_GPIO` | `16` | 0–48 | the pin the testpad is bridged to |
| `CONFIG_SLATE_BACKLIGHT_PWM_FREQ_HZ` | `1000` | 200–39000 | PWM frequency |
| `CONFIG_SLATE_BACKLIGHT_PWM_MIN_PERCENT` | `7` | 1–50 | duty floor under a non-zero brightness. It starts at 1 because a floor of 0 would make brightness 1 an unlit panel that reports itself lit, and the touch wake decides on that report |

`firmware/sdkconfig.defaults` carries the settings this feature was measured with: `CONFIG_ESP32S3_DATA_CACHE_64KB` and `CONFIG_ESP32S3_DATA_CACHE_LINE_64B` for the PSRAM framebuffer path, `CONFIG_FREERTOS_HZ=1000`, `CONFIG_LV_MEM_SIZE_KILOBYTES=2048` with `CONFIG_LV_USE_BUILTIN_MALLOC`, `CONFIG_LV_DEF_REFR_PERIOD=10`, `CONFIG_LV_COLOR_DEPTH_16`, `CONFIG_LV_USE_QRCODE` for the setup QR, and, for the clock, `CONFIG_LWIP_DHCP_GET_NTP_SRV=y` and `CONFIG_LWIP_SNTP_MAX_SERVERS=2`. LVGL 9.5.0 and `espressif/esp_lcd_touch_gt911` 1.2.0~3 are pinned in the components' `idf_component.yml`.

Build flags read by this code: `SLATE_TIME_SELFTEST` (`main.c`), `SLATE_DISPLAY_SELFTEST` (`slate_display`, and forwarded by `firmware/main/CMakeLists.txt`), and `SLATE_SETUP_AP_PASSWORD` (`provision_setup_ap()` in `main.c`; written to NVS only when it differs from the stored value, an empty string clears it, and it never has a default). The other `SLATE_*_SELFTEST` flags `app_main` calls belong to their components; the list is the comment at the top of `firmware/main/CMakeLists.txt`.

The dashboard's `settings.timezone` is the only runtime setting this feature reads.

## Failure modes

On the screen and in the editor:

| Seen | Cause |
|---|---|
| dark screen, panel reachable | `slate_display_init()` failed; the panel runs headless with the API, the setup access point and OTA intact |
| the test pattern never replaced | `slate_ui_init()` failed and kept the current screen |
| no response to touch | `slate_touch_init()` failed; the display runs without an input device |
| `--:--` in the system bar | `slate_time_synced()` is false: no station, setup mode, or no NTP answer |
| `Unsupported by this firmware: <name>` in the editor's time zone list | the dashboard's `settings.timezone` is not in `TIMEZONES`; the panel keeps its previous zone |
| `The panel could not start the identify flash.` in the editor | `POST /identify` failed; the route answers `503 display_unavailable` when `slate_display_identify()` cannot queue the flash |

The log, grouped by cause. `%s` is an `esp_err_t` name.

**A component did not start (`slate`, `main.c`).** Each line names what is missing for this boot; the boot continues.

- `retained log capture unavailable: %s — continuing`
- `store degraded: %s — continuing`, `littlefs unavailable` (W), and `storage was reset during boot — stored configuration and credentials are gone`
- `state store degraded: %s — continuing`, `action bus degraded: %s — continuing`
- `display degraded: %s — continuing headless`, `brightness policy degraded: %s — continuing`
- `HTTP API degraded: %s — continuing`: every later step of `start_api()` was skipped
- `WebSocket diagnostics unavailable: %s — continuing`, `device controls unavailable: %s — continuing`, `integration management unavailable: %s — continuing`
- `direct provider degraded: %s — continuing`, `Home Assistant provider degraded: %s — continuing`, `Shelly provider degraded: %s — continuing`, `Tuya provider degraded: %s — continuing`, `Onkyo provider degraded: %s — continuing`
- `development OTA unavailable: %s — continuing`, `release updates unavailable: %s — continuing`, `core dump retrieval unavailable: %s — continuing`
- `setup access point unavailable: %s — a panel that cannot join a network will need a cable`
- `editor unavailable: %s — the API is unaffected`
- `UI runtime degraded: %s — keeping the current screen`, `configuration API degraded: %s — continuing`
- `event loop: %s — no network this boot`
- `clock degraded: %s — continuing`
- `wifi degraded: %s — continuing`: the provider starts, mDNS and `slate_ha_start()` were skipped
- `direct provider network lifecycle unavailable: %s — continuing`, `Shelly poller unavailable: %s — continuing`, `Onkyo connection task unavailable: %s — continuing`, `Tuya poller unavailable: %s — continuing`, `Home Assistant network lifecycle unavailable: %s — continuing`
- `mDNS degraded: %s — the panel answers at its address only`
- `OTA boot health unavailable: %s`

**The network (`slate`, `network_event`).** `network: down after %u attempt(s), last_error %s` (W) and `network: setup access point wanted — no credentials|could not connect|station lost` (W). What follows is [setup-technical.md](setup-technical.md)'s.

**The build-time passphrase.** `setup access point passphrase set|cleared from the build: %s` (W) on the boot that wrote it.

**The display (`slate_display`).**

- `touch unavailable: %s — continuing without input`
- `backlight on: %s — retrying on each frame`: the first-frame backlight write failed; logged once, retried every frame
- `VSYNC timeout after framebuffer switch`: no VSYNC within 100 ms of a flush; the frame was completed by force
- `flush: %s`: `esp_lcd_panel_draw_bitmap()` failed
- `first frame level %u%% out of range; keeping %u%%` (W)
- `setup Wi-Fi QR payload does not fit`, `encoding setup Wi-Fi QR`: the card or banner was drawn without its QR
- `cleanup %s: %s` (W): a release step failed after a failed bring-up
- A bring-up step that failed is logged by `ESP_RETURN_ON_ERROR` as the function name and line followed by `I2C bring-up`, `expander bring-up`, `CH422G`, `CH422G bring-up`, `RGB panel`, `VSYNC callback`, `panel reset`, `panel init` or `framebuffers`

**The PWM backlight (`slate_display`).** Every error line here means the build fell back to on/off.

- `backlight PWM GPIO%d cannot drive an output; staying on/off`
- `backlight PWM GPIO%d is <owner>; staying on/off`, where the owner is `an RGB data line`, `the module's own flash or PSRAM`, `a USB Serial/JTAG pad`, `a panel timing signal`, `the I2C bus` or `the touch interrupt`
- `backlight PWM GPIO%d is the UART0 console; dimming it takes that port with it` (W): accepted
- `backlight PWM timer at %d Hz: %s; staying on/off`, `backlight PWM channel on GPIO%d: %s; staying on/off`
- `backlight duty: %s`: a duty write failed; at 0 % the enable was released anyway
- Success is the info line `backlight dimming on GPIO%d: %d Hz, %d-bit duty, floor %d%%; EXIO2 remains the enable`

**The bring-up pattern (`slate_display`).** `backlight on: %s`, `backlight off: %s`, and `backlight restored by the safety timer rather than by a touch` (W).

**Touch (`slate_touch`).**

- `no LVGL display; touch has nothing to report coordinates against`
- `controller read: %s (%u so far)`, `coordinate read: %s (%u so far)` (W): the GT911 stopped answering; at most one line per 10 s
- `coordinate outside the panel: ESP_ERR_INVALID_RESPONSE (%u so far)` (W): the controller reports a different resolution; the point was clamped
- `no sample for %lld ms; the hold starts again` (I): the LVGL task did not poll the controller for over 1 s during a press, so the ten-second hold is timed from this sample
- A bring-up step that failed is logged by `ESP_RETURN_ON_ERROR` with `interrupt line as output`, `interrupt line low`, `reset line`, `panel IO` or `GT911`; then `touch unavailable` above

**The clock (`time`).** `unknown timezone "%s" — keeping the previous timezone` (W; not logged for a name of `SLATE_TIME_ZONE_MAX_LEN` (40) bytes or more, which is refused as `ESP_ERR_NOT_FOUND` before the lookup), which `slate_ui` follows with `timezone %s unavailable: ESP_ERR_NOT_FOUND — keeping the previous timezone` (W); `starting SNTP: %s` (W).

**`tools/tz/generate.sh`** exits 1 with `no zoneinfo at <dir>` when the directory does not exist, and fails with `only <n> zones found under <dir> — that is not a tz database` when it finds fewer than 100.

## Tests

- `editor/tests/settings.test.ts` (`node --test`, [testing.md](../guides/testing.md#editor-tests)):
  - `the editor list is exactly the firmware timezone list` reads `slate_time_zones.inc` and compares its names, in order, with `TIMEZONES`. It enforces [invariant 6](../invariants.md): the editor offers exactly the time zones the firmware can apply.
  - `changing timezone preserves every unrelated setting` checks that `withTimezone()` changes or deletes `settings.timezone` and nothing else. It enforces [invariant 7](../invariants.md).
- `SLATE_TIME_SELFTEST` (`time_selftest()` in `main.c`) sets `Europe/Warsaw` and checks four instants on both sides of its 2026 daylight-saving changes (29 March, 01:59 to 03:00; 25 October, 02:59 back to 02:00) for local date, time and `tm_isdst`, then restores the previous zone. It logs `timezone selftest passed: Europe/Warsaw DST boundaries` or `timezone selftest case <n> failed`. **CI does not compile it.**
- `SLATE_DISPLAY_SELFTEST` (`slate_display_selftest()`) builds the setup card and the recovery banner on the LVGL task from a 32-byte SSID and a 64-byte passphrase and checks 13 things: that each fixture encoded its QR (so the text column is the narrow one), that the card's join row stays one line high and truncates with an ellipsis, that a short SSID renders in full in the same place, that the passphrase is printed in full, that no row runs into the one below it on either presentation, and that no presentation is left behind. It declines with `setup selftest skipped: …` when the panel did not initialise or a real setup card is on screen, which `app_main` logs as `setup card selftest did not run`. It ends with `selftest: <n> check(s), <n> failure(s)`.
- CI's `Compile hardware self-tests` step in `.github/workflows/ci.yml` compiles `SLATE_DISPLAY_SELFTEST` together with `.github/sdkconfig.ci-pwm`, which is the only CI build containing the PWM backlight path. Compiling is all it does; self-tests run only on a panel ([testing.md](../guides/testing.md#firmware-self-tests)).

Not covered by any test: the boot order and its degraded paths; the renderer's priority during a flash write, measured once for #195 with a probe that is not in the tree; the RGB timings, the flush gate and the VSYNC timeout (the boot log's measured VSYNC period is the only check); the backlight duty mapping and the pin refusals; the GT911 reset and address selection, the press and hold observers and the fault handling; the CH422G driver; SNTP; and `tools/tz/generate.sh` itself, beyond invariant 6's check that its two outputs agree. The bring-up pattern's corner targets and crosshair are the manual check for touch coordinates.

## See also

- [panel-user.md](panel-user.md): what the user sees.
- [DESIGN.md §6](../DESIGN.md#6-firmware): the stack, the memory budget and the reasoning behind two PSRAM framebuffers, the VSYNC gate and the bounce buffer.
- [brightness-technical.md](brightness-technical.md): the schedule behind `slate_display_brightness_set()`, the boot level and the press observer.
- [setup-technical.md](setup-technical.md): when the setup card and banner are shown.
- [backlight-dimming.md](../guides/backlight-dimming.md): the hardware modification.
- [development.md](../guides/development.md#generated-inputs): generating the zone tables, and the build variants.
- [One board until someone brings another](../decisions/architecture.md#one-board-until-someone-brings-another): why the pins and timings are constants.
