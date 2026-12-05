# Brightness: technical

`firmware/components/slate_brightness` decides the backlight level: the day level, the night level inside a local-time window, a blank screen after inactivity, and full brightness while the setup card, the setup banner or the factory reset card is on screen. It owns no UI objects. It reads the active configuration's settings, reads the clock through `slate_time`, and drives the backlight through `slate_display`'s task-safe boundary (`slate_display_brightness_set()`), which owns what a level means on each board. The reasoning is in [DESIGN.md §3.3](../DESIGN.md#33-schema), [§9.4](../DESIGN.md#94-when-the-network-goes-away-later) and the backlight entry of [§16](../DESIGN.md#16-open-questions).

## Data flow

### Boot

1. `start_display()` in `firmware/main/main.c` calls `slate_brightness_boot_level()` and passes the result to `slate_display_set_first_frame_level()`, before `slate_display_init()`. `boot_level()` reads the NVS key `bl_level` (`SLATE_KEY_BACKLIGHT`) through `slate_store_u32_get()` once and caches it; a missing key, `0` or a value above `100` gives `BRIGHTNESS_DEFAULT_LEVEL` (100). So the first frame lights at the level the schedule last applied, not at a guess about the time.
2. `start_brightness()` calls `slate_brightness_init()` right after the display. It refuses with `ESP_ERR_INVALID_STATE` when `slate_display_ready()` is false. Otherwise it creates the mutex `s_lock`, loads `default_settings()` (day and night 100, no night window, no inactivity timeout, touch wake on), sets `s_configured` false, starts the boot hold (`s_boot_hold_until_us`, now plus `BRIGHTNESS_BOOT_HOLD_US`, 120 s), starts the task `slate_bright`, registers `on_touch_press()` with `slate_touch_set_press_observer()`, sets `s_ready`, runs one `service_locked()` and logs the ready line. `main.c` logs any failure and keeps booting.

### Configuration

`rebuild_on_task()` in `firmware/components/slate_ui/slate_ui.c` calls `slate_brightness_configure(&config->settings)` each time it activates a configuration, after the time zone. `slate_brightness_configure()`:

1. starts from `default_settings()` and takes each field the parser marked present (`has_brightness_day`, `has_brightness_night`, `has_screen_off_after`, `has_wake_on_touch`); `level_value()` clamps levels to 0–100 with a warning; `screen_off_after` counts only above 0, converted from minutes to microseconds;
2. parses `night_start` and `night_end` with `parse_clock()` (strict `HH:MM`, 00:00–23:59) and enables `night_schedule` only when both parse and differ; otherwise, if either was given, it warns and leaves the window off;
3. takes `s_lock` for up to 1000 ms, replaces `s_settings`, sets `s_configured`, restarts the inactivity timer (`s_last_activity_us`), clears `s_inactivity_blanked`, and applies at once with `apply_locked()`;
4. logs the `configured …` line only when the settings differ from the previous ones (`settings_equal()`) or on the first call, and notifies the task.

Its return value is `apply_locked()`'s. `slate_ui` logs a failure and activates the configuration anyway.

### The policy loop

`brightness_task()` wakes every `BRIGHTNESS_CHECK_PERIOD_MS` (1000 ms) or on a task notification, takes `s_lock` and runs `service_locked()`:

- while `slate_display_setup_active()` is true it resets `s_last_activity_us` to now and clears `s_inactivity_blanked`, so setup time is not charged to the inactivity timer;
- otherwise, with a timeout configured and at least that long since the last activity, it sets `s_inactivity_blanked`;
- then it calls `apply_locked()`.

`current_input_locked()` assembles a `policy_input_t`: `synced` from `slate_time_synced()`, the local minute of the day from `slate_time_localtime()` (a conversion failure counts as unsynced), the blanked flag, the cached boot level, and `boot_hold` from `boot_hold_active()`. The hold is in force while the clock is unsynced, and either no configuration has arrived or the configuration has a night window, and `s_boot_hold_until_us` has not passed. A configuration without a night window ends it, because there is only one level it could be.

`policy_target()` turns settings and input into a `policy_target_t` (a level and a `target_reason_t`), first match wins:

| Reason | Condition | Level |
|---|---|---|
| `TARGET_SETUP` | `slate_display_setup_active()`: the setup card, the setup banner or the factory reset card is on screen | 100 |
| `TARGET_INACTIVITY` | `s_inactivity_blanked` | 0 |
| `TARGET_NIGHT` | night window configured, clock synced, `minute_is_night()` | `night` |
| `TARGET_BOOT` | boot hold in force | remembered boot level |
| `TARGET_DAY` | otherwise | `day` |

`minute_is_night()` treats the window as `[start, end)` in minutes since local midnight and wraps midnight when `start > end`. An unsynced clock is never night.

### Applying a level

`apply_locked()` computes the level the display should report: 100 in setup; on `SLATE_DISPLAY_BACKLIGHT_ON_OFF`, 0 for a target of 0 and 100 for anything else; on `SLATE_DISPLAY_BACKLIGHT_PWM`, the target itself. It calls `slate_display_brightness_set()` only when `slate_display_brightness_level()` differs, so the one-second loop does not write the expander or the LEDC channel when nothing changed. On success it:

- calls `remember_boot_level()` for `TARGET_DAY` and `TARGET_NIGHT` only, so a reboot out of inactivity or setup comes back to the schedule;
- logs the `<reason> target … -> backlight …` line when the level or the reason changed.

What a level becomes on the hardware (on/off through the CH422G enable, or LEDC duty above `CONFIG_SLATE_BACKLIGHT_PWM_MIN_PERCENT`) is `slate_display`'s, documented in [panel-technical.md](panel-technical.md) and [Backlight dimming](../guides/backlight-dimming.md#what-the-firmware-does-with-it).

`remember_boot_level()` writes `bl_level` with `slate_store_u32_set()` only for a non-zero level that differs from the cached one, which is about twice a day and on a configuration change, so it writes on the policy lock. A failed write warns once, sets `s_boot_level_write_failed` and is not retried for `BRIGHTNESS_WRITE_RETRY_US` (60 s); the cached boot level stays at the last stored value.

### Touch

`slate_touch` calls `on_touch_press()` on the LVGL task once per press as it sees one, which can be more than once per physical touch: a failed controller read ends a press that was not consumed, and the next good sample starts a new one; a `true` return consumes the press through release, so it never reaches a tile. The observer:

1. takes `s_lock` for up to 100 ms; if the policy is not ready or the lock is busy it consumes the press when the backlight is at 0 and does nothing else;
2. computes the level the policy would resume to with `s_inactivity_blanked` cleared, and passes it with the dark flag, the blanked flag and `wake_on_touch` to `touch_decision()`:

| Screen | Resume level | `wake_on_touch` | Consumed | Wakes | Restarts the timer |
|---|---|---|---|---|---|
| lit | any | any | no | no | yes |
| dark, blanked by inactivity | above 0 | true | yes | yes | yes |
| dark, blanked by inactivity | above 0 | false | yes | no | no |
| dark | 0 (scheduled off) | any | yes | no | yes, and clears the blanked flag |
| dark, not blanked by inactivity | above 0 | any | yes | no | no |

3. on a wake or a scheduled-off press, clears `s_inactivity_blanked` and calls `apply_locked()`, logging the wake or its deferral;
4. releases the lock and notifies the task.

With `wake_on_touch` false, a touch clears `s_inactivity_blanked` only while the resume level is 0 (the scheduled-off row), and otherwise only `slate_brightness_configure()` and setup mode clear it, so the screen stays dark until a configuration is activated, setup details appear, the panel reboots, or it is touched while the scheduled level is 0 and the schedule then moves above 0.

## Schema

The input is the `settings` object of the dashboard document; its format is in [CONFIGURATION.md](../CONFIGURATION.md#settings). `slate_config`'s `build_settings()` fills `slate_config_settings_t`: an integer field is present only when it is a finite whole JSON number, `wake_on_touch` only when it is a JSON boolean, and a string only when it is a JSON string. There is no schema-1 validation of these values; this component clamps or ignores them as described above.

Persisted state is one NVS value:

| Key | Constant | Type | Value |
|---|---|---|---|
| `bl_level` | `SLATE_KEY_BACKLIGHT` in `slate_store.h` | `u32` | the last non-zero level applied for `TARGET_DAY` or `TARGET_NIGHT`, 1–100. Absent until the first one; erased with NVS by a factory reset. |

## Interfaces

`firmware/components/slate_brightness/include/slate_brightness.h`:

| Function | Called from | Contract |
|---|---|---|
| `esp_err_t slate_brightness_init(void)` | `start_brightness()` in `main.c`, once, after `slate_display_init()` | Starts the task and the touch observer. `ESP_ERR_INVALID_STATE` when called twice or when the display is not ready; `ESP_ERR_NO_MEM` when the mutex or the task cannot be created; otherwise what `slate_touch_set_press_observer()` returned. |
| `uint8_t slate_brightness_boot_level(void)` | `start_display()` in `main.c` | The level the first frame lights at, 1–100. Safe before `slate_brightness_init()`. |
| `esp_err_t slate_brightness_configure(const slate_config_settings_t *settings)` | `rebuild_on_task()` in `slate_ui.c` | Copies the settings synchronously and applies them. `ESP_ERR_INVALID_STATE` before init, `ESP_ERR_INVALID_ARG` for `NULL`, `ESP_ERR_TIMEOUT` when `s_lock` is not free within 1000 ms, otherwise `slate_display_brightness_set()`'s result. |
| `esp_err_t slate_brightness_selftest(void)` | `app_main()`, only with `SLATE_BRIGHTNESS_SELFTEST` | Runs the policy checks without touching the display. `ESP_FAIL` on any failed check. |

The component calls `slate_display_ready()`, `slate_display_setup_active()`, `slate_display_backlight_mode()`, `slate_display_brightness_level()` and `slate_display_brightness_set()` from `slate_display`; `slate_time_synced()` and `slate_time_localtime()` from `slate_time`; `slate_touch_set_press_observer()` and `slate_touch_ready()` from `slate_touch`; `slate_store_u32_get()` and `slate_store_u32_set()` from `slate_store`.

## Configuration

The component has no Kconfig options. The backlight variant is chosen by `slate_display`'s `CONFIG_SLATE_BACKLIGHT_PWM` and the options beside it, listed in [Backlight dimming](../guides/backlight-dimming.md#building-the-firmware-for-it); the policy reads the outcome through `slate_display_backlight_mode()`.

Compile-time constants in `slate_brightness.c`:

| Constant | Value | Meaning |
|---|---|---|
| `BRIGHTNESS_CHECK_PERIOD_MS` | 1000 | the policy loop's period |
| `BRIGHTNESS_BOOT_HOLD_US` | 120 s | longest the remembered level stands while the clock is unsynced |
| `BRIGHTNESS_WRITE_RETRY_US` | 60 s | back-off after a failed `bl_level` write |
| `BRIGHTNESS_ERROR_LOG_PERIOD_US` | 60 s | repeat interval of an unchanged apply error |
| `BRIGHTNESS_DEFAULT_LEVEL` | 100 | level for absent settings and for a panel with no `bl_level` |
| `BRIGHTNESS_TASK_STACK`, `BRIGHTNESS_TASK_PRIORITY` | 4096, 3 | the `slate_bright` task |

Build flag: `-DSLATE_BRIGHTNESS_SELFTEST=1` compiles and runs the self-test at boot; see [Firmware self-tests](../guides/testing.md#firmware-self-tests).

## Failure modes

Nothing in this feature puts text on the screen or returns an API error; a dashboard is never refused because of its brightness settings. What follows is the log, tag `brightness` unless noted.

**The display or the policy did not start.** The schedule does nothing and the backlight stays where `slate_display` left it.

- `brightness policy degraded: <error> — continuing` (ERROR, tag `slate`): `slate_brightness_init()` failed. `ESP_ERR_INVALID_STATE` here usually follows `display degraded: …`.
- `brightness settings unavailable: <error>` (WARN, tag `slate_ui`): `slate_brightness_configure()` failed. `ESP_ERR_INVALID_STATE` means the policy never started; `ESP_ERR_TIMEOUT` that the lock was held for a second; anything else is the apply error below. The configuration is activated anyway.

**The backlight refused a level.**

- `<reason> target <n>%: <error>` (ERROR): `slate_display_brightness_set()` failed, for example an I²C error on the CH422G, or `ESP_ERR_INVALID_STATE` when a setup or factory reset presentation appeared between the policy's check and its write. Logged when the error, level or reason changes and otherwise once a minute; the loop retries every second.
- `touch wake deferred; backlight remains off` (WARN): a touch should have woken the screen and the apply failed or left the level at 0.

**Settings were out of range or malformed.** The panel uses the nearest valid value or no night window.

- `brightness_day <n> is below 0; using 0`, `brightness_day <n> is above 100; using 100`, and the same for `brightness_night` (WARN).
- `night schedule ignored: expected distinct HH:MM start and end` (WARN): one of `night_start` and `night_end` is missing, malformed or equal to the other.

**The boot level could not be stored.**

- `remembering <n>% for the next boot: <error> — boots will light at <m>%` (WARN): the `bl_level` write failed. Logged once per run of failures; retried after 60 s.

Informational lines an operator reads to see the policy work: `brightness policy ready; <n>% stands until the clock syncs, a configuration without a night window arrives, or 120 s pass; touch wake attached|unavailable`, `configured day <n>%, night <n>%, schedule enabled|disabled, screen off <n> min, wake on touch yes|no`, `<reason> target <n>% -> backlight <n>% (pwm|on/off)` and `backlight woken by touch`. `touch wake unavailable` means the touch controller did not come up; the observer is registered anyway and never called.

## Tests

- **Firmware self-test** `SLATE_BRIGHTNESS_SELFTEST`, in `slate_brightness.c` and run from `app_main()` after the network starts. It logs `selftest: <label> PASS|FAIL` per check through its own `SELFTEST_CHECK` macro and ends with `selftest: <n> failure(s)`. Its checks cover `parse_clock()` bounds and format, `minute_is_night()` on overnight and same-day windows with inclusive start, exclusive end and equal boundaries, `policy_target()` for synced night and day, an unsynced clock that cannot enter night, the boot hold and a synced clock outranking it, `boot_hold_active()` for each of its ending conditions, setup outranking inactivity and the schedule, and `touch_decision()` for a lit screen, an inactivity wake with touch wake on and off, and a scheduled-off screen with and without overlapping inactivity. It runs only the pure functions and does not change the display.
- **CI** compiles it, together with the PWM overlay `.github/sdkconfig.ci-pwm`, in the `Compile hardware self-tests` step of `.github/workflows/ci.yml`. It does not run it; that needs a panel.
- **Host tests**: none for this component. `editor/tests/settings.test.ts::changing timezone preserves every unrelated setting` checks that the editor's time zone control leaves other settings, brightness ones included, untouched: [invariant 7](../invariants.md).
- **Not covered**: `slate_brightness_configure()` (clamping, schedule parsing, change detection), `apply_locked()` (on/off quantisation, skipped writes, error throttling), `remember_boot_level()` and its back-off, the inactivity timer in `service_locked()`, the lock timeout in `on_touch_press()`, and anything on a modified board.

## See also

- [brightness-user.md](brightness-user.md): the same behaviour for the person setting it.
- [CONFIGURATION.md, Settings](../CONFIGURATION.md#settings): the format of the settings.
- [Backlight dimming](../guides/backlight-dimming.md): the board modification, its Kconfig options and how to check it.
- [panel-technical.md](panel-technical.md): `slate_display`'s backlight boundary, `slate_time` and `slate_touch`.
- [DESIGN.md §16](../DESIGN.md#16-open-questions): why the variant is configured rather than detected.
