# Dashboard: technical

The runtime behind the dashboard document: how a configuration is parsed and validated (`slate_config`), kept in flash (`slate_store`), built into LVGL objects and torn down (`slate_ui`), and themed (`slate_theme`), and how provider state reaches the tiles. The document format itself is [`CONFIGURATION.md`](../CONFIGURATION.md); the HTTP routes that carry it are [`API.md`](../API.md#get-put-and-validate-config); the reasoning is [DESIGN.md §3](../DESIGN.md#3-configuration-format), [§6.4](../DESIGN.md#64-ui-lifecycle), [§6.5](../DESIGN.md#65-modes), [§7](../DESIGN.md#7-component-library) and [§8](../DESIGN.md#8-theming), with [ADR-1](../decisions/architecture.md#adr-1-firmware-is-fixed-the-ui-is-data), [ADR-2](../decisions/architecture.md#adr-2-semantic-components-not-primitives) and [ADR-6](../decisions/architecture.md#adr-6-assets-are-compiled-into-the-firmware). What the user sees is in [the user document](dashboard-user.md).

## Data flow

### Components

| Component | Owns | Depends on |
|---|---|---|
| `firmware/components/slate_config` | JSON to owned model: `slate_config_parse()`, the schema-1 validator, the `invalid_config` report. No transport, no global state | `json` (cJSON), `slate_state` (id lengths, `SLATE_STATE_MAX_RESOURCES`), `slate_store` (`SLATE_CONFIG_MAX_BYTES`), `slate_theme` (theme ids) |
| `firmware/components/slate_store` | NVS and the LittleFS partition: the stored dashboard, plus the secrets and settings other features keep there | `nvs_flash`, `joltwallet/littlefs`, `mbedtls`, `bootloader_support` |
| `firmware/components/slate_theme` | the compiled themes, fonts and icon glyphs | `lvgl` |
| `firmware/components/slate_ui` | the LVGL tree: `slate_ui.c` (lifecycle, bar, pages, navigation, message screens) and the four semantic components `slate_light.c`, `slate_cover.c`, `slate_sensor.c`, `slate_scene.c`, with what they share in `slate_component.c` | `slate_config`, `slate_display`, `slate_state`, `slate_action`, `slate_store`, `slate_theme`, `slate_time`, `slate_brightness`, `slate_wifi` |

`slate_ui` never sees a provider payload and never hands an LVGL object to another task: configuration enters as a `slate_config_t`, state as `slate_resource_t` copies from `slate_state`, and touches leave as `slate_action_request_t` through `slate_action`.

### Boot

1. `app_main` calls `slate_store_init()` before Wi-Fi (the boot order is [the panel's](panel-technical.md)). It creates the store's recursive mutex, derives the device name from the MAC, initialises NVS (erasing it on `ESP_ERR_NVS_NO_FREE_PAGES` or `ESP_ERR_NVS_NEW_VERSION_FOUND`), loads or mints the device token, caches the "is set" flags, increments `boot_count`, and mounts LittleFS (`mount_fs()`, below). A failure is returned, logged by `main`, and the boot continues.
2. After the display is up, `main`'s `start_ui()` calls `slate_ui_init()`. It refuses unless `slate_display_ready()`, sets `s_ready`, registers `schedule_update()` as the wake of both `slate_state_set_wake()` and `slate_action_set_wake()`, and calls `restore_stored()`.
3. `restore_stored()` reads `/slate/config.json` with `slate_store_config_read()`, parses it with `slate_config_parse()` and activates it with `slate_ui_rebuild()`. Each failure shows a message screen instead (see [Failure modes](#failure-modes)) and clears the provider binding set with `slate_state_bind(NULL, 0)`.
4. `start_ui()` then calls `slate_config_api_init()`, which registers the `/config` routes and calls `slate_ui_mode_set()` with the WebSocket's current mode.
5. On `SLATE_WIFI_EVENT_CONNECTED`, `main` calls `slate_ui_network_connected()`. A dashboard ignores it; while a message screen is up (`s_message_active`) it runs `restore_stored()` again, so the card gains its QR code and address.

### Parsing and validation

`slate_config_parse(json, len, &out, &report)` turns one complete document into an owned `slate_config_t`, or into a `slate_config_report_t` that says why not. `*out` is `NULL` on every failure, and the temporary cJSON tree is always deleted before it returns.

1. Request-level checks, each ending the parse with a status and no error list: `len == 0` is `SLATE_CONFIG_PARSE_EMPTY_BODY`; more than `SLATE_CONFIG_MAX_BYTES` (64 KB) is `SLATE_CONFIG_PARSE_TOO_LARGE`; a raw NUL byte, invalid UTF-8 (`input_is_utf8()` refuses overlong forms, surrogates and code points above U+10FFFF) or a `\u0000` escape inside a string (`json_has_escaped_nul()`) is `SLATE_CONFIG_PARSE_INVALID_JSON`.
2. The input is copied into a NUL-terminated buffer and parsed with `cJSON_ParseWithLengthOpts(..., require_null_terminated = true)`, so trailing bytes after the document are `SLATE_CONFIG_PARSE_INVALID_JSON` too.
3. `validate_document()` collects every error rather than stopping at the first. A root that is not an object gets `schema_required`, `theme_required`, `pages_required` and `home_page_not_found` at once. `schema_too_new` ends validation: nothing else in a newer document is diagnosed. Otherwise it checks the theme against `slate_theme_find()`, the pages and their ids, each tile (`validate_tile()`), `home_page`, and last the bar (`validate_bar()`), so that a bar item whose kind contradicts a tile is blamed on the bar item.
4. Each error carries a code, a JSON Pointer path and, for tile errors, the tile id. A tile error goes to `tile_errors` only when the tile's id is present and unique in the document; otherwise it goes to `config_errors`. `tile_id_required` and `duplicate_tile_id` are always document-level. `slate_config_report_json()` builds the `invalid_config` body from the report; the codes are listed in [validation errors](../CONFIGURATION.md#validation-errors).
5. Bindings are deduplicated as they are validated. `remember_binding()` keeps one record per distinct `(provider, resource)` pair with the component that named it first. A second component kind for the same pair, or a 257th distinct pair (`SLATE_STATE_MAX_RESOURCES` is 256), is `binding_required` at the offending path. The count is of distinct pairs because `slate_state_bind()` counts the same quantity after its own collapse; if the two disagreed, validate would accept a document that the write then refuses.
6. A tile whose `type` names no known component is `SLATE_COMPONENT_UNKNOWN`: its geometry is validated, its bindings are not, and it reserves no state.
7. With no errors, `build_config()` copies everything into the model. Settings are copied only when they have the documented JSON type, with `has_*` presence bits so that an omitted setting differs from a zero; `slate_config` does not range-check them. Their consumers judge them when the dashboard is activated.

### Replacing the dashboard

`slate_config_api` owns the route; its order is: parse, `slate_ui_rebuild()`, publish `reloaded` on the WebSocket, then `slate_store_config_write()` (or, for `?transient=1`, keep the body in RAM). [API.md](../API.md#get-put-and-validate-config) is the contract.

`slate_ui_rebuild(config)` is synchronous. It posts `rebuild_work()` to the display task with `slate_display_post()` and a 1000 ms enqueue timeout (`UI_REBUILD_POST_TIMEOUT_MS`), then waits on a binary semaphore with no timeout, because the request and the borrowed `config` live on the caller's stack. The caller may free `config` as soon as it returns. On the display task, `rebuild_on_task()`:

1. Collects the whole document's bindings with `config_bindings()`: bound bar items first, then every binding of every known tile on every page, each with the `slate_kind_t` of its component. Duplicates are left to the store, which keeps one entry per pair ([invariant 4](../invariants.md)).
2. Builds the replacement off-screen with `build_config_tree_at()`. `model_create()` clones the configuration into a reference-counted `ui_model_t`, and `page_index_for()` selects the page whose id is currently visible if the new document still has it, otherwise `home_page`. Only that page is built.
3. Calls `slate_state_bind()` with the binding set. If it refuses, the replacement tree is destroyed and the error returned; the old tree and the old binding set stay live ([invariant 5](../invariants.md)).
4. Applies the settings: `slate_time_set_timezone()` with `settings.timezone`, or `SLATE_TIME_DEFAULT_ZONE` (`"UTC"`) when it is absent, keeping the previous zone if the new one is refused; and `slate_brightness_configure()` with the settings struct. A failure of either is logged and does not stop the activation ([brightness](brightness-technical.md), [panel](panel-technical.md)).
5. `activate_tree()`: `lv_screen_load()` of the new screen, `s_tree` points at it, `update_all()` fills it from the store, and the old tree is destroyed. The first activation after boot deletes `slate_display`'s bring-up screen instead.
6. Clears `s_message_active`, drains the store and updates again, and logs `activated page "<id>": <n> tile(s), <m> binding(s)`.

`slate_ui_restore_stored()` is `restore_stored()` for callers outside boot: `slate_config_api`'s `config_mode` task calls it to replace a transient preview with the stored dashboard when edit mode ends. It fills `slate_ui_config_info_t` (`configured`, `schema`, home-page `tiles`) on success and leaves it zeroed when it shows a message screen instead.

### Building a page

`build_page_tree()` makes one `ui_tree_t`: an LVGL screen, the bar, the content area, the tiles of one page, and one `binding_view_t` per binding of each known tile on that page.

`tree_base()` creates the screen (theme `bg`), the 800×56 bar (`surface`, not clickable) and, when the tree has pages, the 800×424 content area at y = 56 that receives `LV_EVENT_GESTURE`. It starts a 1 s `lv_timer` (`bar_timer_cb()`). The grid arithmetic is fixed in `slate_ui.c` rather than taken from the theme, so changing theme never moves a cell: a tile at `[column, row]` of `[width, height]` is placed at x = 14 + 196 × column, y = 14 + 136 × row, and is 184 × width + 12 × (width − 1) by 124 × height + 12 × (height − 1) px (`UI_MARGIN`, `UI_CELL_WIDTH`, `UI_CELL_HEIGHT`, `UI_GAP`). Bar slot n starts at x = 16 + 64 × n (`UI_BAR_MARGIN`, `UI_BAR_SLOT_WIDTH`); a `_Static_assert` holds the twelve slots to exactly 800 px.

The bar is one of two:

- `build_legacy_bar()` when the document has no `bar`: the clock on the left, the page title centred in 320 px (raised 6 px when there are several pages), the page counter `N / M` under it on a multi-page dashboard, and the provider summary right-aligned in 220 px. `provider_summary()` lists only providers with at least one bound resource. When any is not `online` or `degraded`, it lists those, ordered by `provider_status_rank()` (error, offline, connecting, unconfigured) and joined by ` + `, in `warn` when the worst is connecting or worse and in `text_lo` otherwise; when all are serving it lists the `degraded` ones in `text_lo`; with nothing to list it reads `PROVIDERS ONLINE` in `accent`. In edit mode the same label reads `EDIT MODE` in `warn`.
- `build_configured_bar()` when the document has a `bar`, even an empty one: one non-clickable container per item at its slot. `clock` uses the caption font in one slot and body otherwise; `title`; `page_indicator`, which is left empty on a single-page dashboard; `badge`, an 8 px dot and `provider_display_name()` (the item's `label`, else `Home Assistant`, `External API`, `Shelly`, `Onkyo`, `Tuya`, the names the editor uses, else the provider id); and `build_bar_resource()` for `sensor`, `light` and `cover` items, a reading over a caption, with a dot for light and cover. An unknown item type gets an empty container. `bar_item_complete()` fails the build if a known item did not get its parts.

Each tile starts as `build_tile_shell()` (`surface`, theme `radius` and `pad`, clickable), then its component builder:

- **Light** (`slate_light_build()`): `compact` when the width is 1 (1×1, 1×2), `build_large()` at 2×2, `build_wide()` otherwise (2×1, 4×1). The compact variant toggles on a tap anywhere on the tile (`toggle_event()` on the tile); the wide and large variants register it on an invisible power area around the icon instead (`make_power_target()`, `view->power`), because a tap on a slider's track away from its knob falls through to the tile. The area is 50 px wide over the whole content height at 2×1 and 4×1 (`LIGHT_WIDE_POWER_WIDTH`, ending before the slider at x 52, which a `_Static_assert` keeps) and 64×64 px at 2×2 (`LIGHT_LARGE_POWER_SIZE`, above the knob's reach). It is created after the sliders, so LVGL searches it first: otherwise a knob at the bottom of its range, whose touch area reaches across the icon, would take a tap on the icon as `set_brightness`. `slate_light_update()` makes that target clickable only while the resource is `OK`, nothing is pending and it advertises `toggle`. Sliders are 12 px tall with a 34 px extended click area (`LIGHT_SLIDER_TOUCH_EXPAND`, a `_Static_assert` keeps the target at 80 px or more) limited to the knob by `LV_OBJ_FLAG_ADV_HITTEST`; `LV_EVENT_VALUE_CHANGED` only updates the value label, `LV_EVENT_RELEASED` dispatches `set_brightness` or `set_color_temperature`. The colour-temperature range is the advertised one, else the current value ± 1500 K, else 2000 to 6500 K.
- **Cover** (`slate_cover_build()`): compact at 1×1 with a tap `toggle`; at 1×2 (vertical) and 2×1 (horizontal) three 48 px buttons dispatching `open`, `stop` and `close`.
- **Sensor** (`slate_sensor_build()`): not clickable; a leading icon only at width 2 or more. `slate_sensor_format_value()` owns precision (temperature 1 decimal, humidity 0, pressure 2, power and unspecified 2, 1 or 0 by magnitude below 10, below 100, or above) and never prints `-0`; the bar uses the same function. The value font steps from `hero` (up to 5 characters) to `body` (up to 15) to `caption`.
- **Scene** (`slate_scene_build()`): with one binding the tile itself is the button; with two to five, a flex row of `surface_alt` buttons, each with its own `binding_view_t`. A tile `label` applies only to the single-scene tile.
- **Unknown component** (`build_unknown_tile()`): the text `Unknown component` and the type, in `warn`.
- `build_known_tile()` is a generic shell for a known component without a semantic builder; all four current components have one, so it is not reached.

A tile `icon` is looked up with `slate_icon_find()`; a name the firmware does not carry renders `SLATE_ICON_IMAGE_BROKEN_VARIANT`. A single-line label is held to one line by `slate_component_label_one_line()`, which sets `LV_LABEL_LONG_DOT` and an explicit one-line height; a label whose font changes later must call it again. Finally `bubble_gestures_to_content()` marks every descendant of the tile to bubble gestures to the content area, except sliders and arcs, which keep their horizontal drags.

### Page navigation

`page_gesture_cb()` on the content area ignores a gesture whose target sits under a slider or arc (`page_gesture_target()`). `LV_DIR_LEFT` goes to the next page and `LV_DIR_RIGHT` to the previous one; past either end `navigate_page()` returns `ESP_ERR_NOT_FOUND` and nothing happens. It builds the target page from the same `ui_model_t` (another reference) and activates it with `activate_tree()`. It does not call `slate_state_bind()`: the binding set already covers every page, so hidden pages stay subscribed and the new page shows current state at once. It logs `switched to page "<id>" in <n> us`. Navigation is not gated by edit mode.

### How state reaches tiles

1. `slate_state` and `slate_action` call the registered wake, `schedule_update()`, from whichever task published. It sets `s_update_posted` with a compare-and-swap and posts `update_work()` with `slate_display_post(..., 0)`, without blocking. If the queue is full it clears the flag, and the next tick of the bar timer catches up.
2. On the display task, `update_work()` clears the flag, drains the store with `slate_state_drain()` (the per-change callback discards its argument: the runtime reads current values instead), and calls `update_all()`.
3. `update_all()` calls `slate_state_get()` for every `binding_view_t` of the visible page and `update_view()` for each, then `update_bar()`.
4. `update_view()` reads the action overlay with `slate_action_feedback()` and hands the resource and the overlay to `slate_light_update()`, `slate_cover_update()`, `slate_sensor_update()` or `slate_scene_update()`. While the phase is `SLATE_ACTION_PENDING` a light or a cover renders `feedback.optimistic` instead of the confirmed state. `style_presentation()` then sets the tile's opacity to 50 % for `SLATE_PRESENT_STALE` and `SLATE_PRESENT_UNAVAILABLE`, and a 2 px outline: `warn` for `SLATE_PRESENT_MISSING_PROVIDER`, `SLATE_PRESENT_INCOMPATIBLE` or `SLATE_ACTION_ERROR`, `accent` while pending. It is an outline rather than a border because a border changes the content box and moved the tile's children under the finger.
5. `slate_component_is_placeholder()` is true for `MISSING`, `MISSING_PROVIDER` and `INCOMPATIBLE`; each component then hides its content and shows `slate_component_placeholder_text()`: `provider:resource`, plus `Expected <kind>, got <kind>` for an incompatible one. A light's pending outline pulses between 40 % and full opacity every 650 ms; a moving cover's direction arrow pulses every 500 ms. Both animations take the LVGL object as their variable, so deleting the object deletes the animation.
6. `bar_timer_cb()` runs every second: it drains and calls `update_all()`, which rewrites the clock (`%H:%M` from `slate_time_localtime()`, `--:--` until `slate_time_synced()`), recolours badges from `slate_state_provider_status()` (`accent` online, `warn` connecting, degraded or error, `text_lo` unconfigured or offline), and refreshes bound bar items. `update_bar_resource()` touches LVGL only when the text changed, and steps the reading from `body` to `caption` when it does not fit its slots.

The presentation of a resource is computed by `slate_state`, and the action phases and their timings by `slate_action`; both are in [the providers technical document](providers-technical.md).

### Actions

A component event calls `slate_action_dispatch()` with a provider-neutral request, and only when `slate_component_actions_enabled()`. A refused dispatch is logged and changes nothing on screen; capability checks happen in the bus before any adapter sees the request ([invariant 1](../invariants.md)). Every control is also disabled unless the resource is `SLATE_PRESENT_OK`, nothing is pending on it, and its capabilities include the action. A cover's stop button does not also need the cover to be moving: a provider that cannot report motion would otherwise offer a stop that can never be tapped.

### Edit mode

`slate_component.c` keeps one atomic action state: `ACTIONS_NORMAL`, `ACTIONS_EDIT` or `ACTIONS_RESTORING`. `slate_ui_mode_set(true)` stores `ACTIONS_EDIT`, which suppresses actions at once, and sets `s_edit_mode` for the legacy bar's `EDIT MODE` label; `slate_ui_mode_set(false)` stores `ACTIONS_RESTORING`, which still suppresses them. `slate_ui_mode_restore_complete()` moves `ACTIONS_RESTORING` to `ACTIONS_NORMAL` with a compare-and-swap, so a return to edit mode during the restore keeps actions off. Both are safe from any task; the bar redraw is queued through `schedule_update()`.

The callers are `slate_config_api`, which follows the WebSocket mode and calls `slate_ui_mode_restore_complete()` after its `config_mode` task has restored the stored dashboard, and `slate_control_api`, which enters edit mode before a factory reset so that the finger still on the glass cannot become an action. A configured bar shows no edit-mode marker.

### Message screens

`show_message()` posts `message_work()`, which builds `build_message_tree()` and, when asked, clears the binding set with `slate_state_bind(NULL, 0)` before activating it. The tree uses `slate_theme_default()` whatever the stored theme says, has no pages (so no content area and no swipes), and puts the title in the legacy bar. The card is 650×250 px, or 720×330 px with a 220 px QR code of `http://<ip>/` (black on white, with a quiet zone) when `slate_wifi_status()` reports a station address. The URL buffer is cleared with `explicit_bzero()` after use.

### Teardown

`tree_destroy()` deletes the bar timer, deletes the screen with `lv_obj_delete()` (which deletes every child and the animations bound to them), frees the view arrays and releases the model. The model is freed with the last tree that references it, so a replacement and a page switch share one clone. Rebuilds must be memory-idempotent: [DESIGN.md §6.4](../DESIGN.md#64-ui-lifecycle) and [S-1](../DESIGN.md#s-1--rebuild-idempotency-critical).

### Theming

`slate_theme.c` holds a fixed array of themes, `THEMES[]`; index 0 is the default. Both share the geometry (`radius` 18, `gap` 12, `pad` 14) and the typefaces, so changing theme changes colours only.

| Token | `midnight` | `minimal-light` | Used for |
|---|---|---|---|
| `bg` | `0x101114` | `0xD8D3C9` | the screen |
| `surface` | `0x1A1C21` | `0xF7F5F0` | the bar, tiles, the message card, a single-scene tile |
| `surface_alt` | `0x22252B` | `0xC9C3B8` | slider tracks, cover buttons, scene-bar buttons |
| `text_hi` | `0xF2F5F9` | `0x1F2933` | names, values, slider knobs |
| `text_lo` | `0x8A94A6` | `0x4A5661` | captions, units, idle icons and dots |
| `accent` | `0x6C8CFF` | `0x2F6671` | on and active state, slider fill, pending outline, scene success fill |
| `on_accent` | `0x101114` | `0xFFFFFF` | icon and name on the scene success fill |
| `warn` | `0xF5A524` | `0x9A442F` | placeholders, warning outlines, connection trouble |

The fonts are `slate_font_hero_44`, `slate_font_body_20`, `slate_font_caption_15`, `slate_font_icons_28` and `slate_font_icons_48`, generated with the glyph header `slate_icons.h` into `firmware/components/slate_theme/assets/` by `tools/fonts/generate.sh` from `tools/fonts/icons.txt` ([generated inputs](../guides/development.md#generated-inputs)). `slate_icon_find()` maps an icon name to its glyph. `slate_diagnostic_palette()` is a fixed palette for `slate_display`'s test patterns and is not a theme.

### Storage

| Where | What | Persists across |
|---|---|---|
| LittleFS partition `littlefs` (3.75 MB), mounted at `/slate` | `/slate/config.json`, the stored dashboard (`SLATE_CONFIG_PATH`) | reboot and firmware update; erased by factory reset |
| | `/slate/config.tmp`, the staging file of a write; deleted at every mount | nothing |
| | `/slate/www/`, the editor bundle, owned by [the editor](editor-technical.md) | reboot; the editor rewrites it when the image's bundle changes |
| NVS namespace `slate` | `fs_ready`, the marker that this panel has had a filesystem | reboot and firmware update; erased by factory reset |
| | `boot_count`, `dev_token`, `admin_auth`, `int_keys`, `ha_url`, `ha_token`, `tuya_rg`, `tuya_aid`, `tuya_sec`, `tuya_uid`, `wifi_ssid`, `wifi_pass`, `wifi_rev`, `ipv4`, `setup_ap_pass`, `upd_sched`, `bl_level`, kept here for other features | the same |

A transient preview is never written: `slate_config_api` holds it in RAM, and a reboot shows the stored document. Both partitions lie outside `ota_0` and `ota_1` ([DESIGN.md §6.3](../DESIGN.md#63-partition-table)).

- **Write.** `slate_store_config_write()` refuses an empty document (`ESP_ERR_INVALID_ARG`), one over 64 KB (`ESP_ERR_INVALID_SIZE`) and an unmounted filesystem (`ESP_ERR_INVALID_STATE`). Under the store mutex it writes `/slate/config.tmp`, flushes and `fsync()`s it, and `rename()`s it over `config.json`, so a power cut leaves the previous document whole.
- **Read.** `slate_store_config_read()` treats a missing or zero-byte file as `ESP_ERR_NOT_FOUND`, refuses a file over 64 KB with `ESP_ERR_INVALID_SIZE`, and returns a NUL-terminated buffer the caller frees, allocated in PSRAM when possible.
- **Mount.** `mount_fs()` first mounts without formatting. If that fails, it formats and remounts; if `fs_ready` was already set, this was a provisioned panel losing its dashboard, so it logs an error and sets the flag `slate_store_storage_was_reset()` returns. `init_nvs()` sets the same flag when it has to erase NVS. `main` logs it and `GET /status` reports it.
- **Factory reset.** `slate_store_factory_reset()` erases NVS first (the secrets), then formats LittleFS, mints a new device token and remounts. Every step runs even after an earlier one fails, and the first error is returned. The caller must reboot, because erasing NVS invalidates handles other ESP-IDF components hold.

`joltwallet/littlefs` is pinned to exactly `1.22.3` in `firmware/components/slate_store/idf_component.yml`: the component decides the on-disk format, and a change that fails to mount reformats the partition.

### Tasks and locking

- **One LVGL owner.** Everything in `slate_ui` that touches LVGL runs on `slate_display`'s task, reached through `slate_display_post()`; `s_tree` is read and written only there. `slate_ui_rebuild()`, `slate_ui_restore_stored()` and `show_message()` block their caller until the work has run, so they must not be called from the display task itself, which would wait on its own queue.
- **Atomics instead of locks** for what other tasks touch: `s_update_posted`, `s_edit_mode`, `s_message_active` and the component action state. `s_ready` is written once, in `slate_ui_init()`.
- **`slate_config`** has no shared state and runs on its caller's task: the HTTP server's for the API, `app_main`'s at boot, the `config_mode` task or the event loop for a restore.
- **`slate_store`** serialises its NVS and file operations with one recursive mutex. `slate_store_init()` must run once from `app_main` before Wi-Fi starts; `slate_store_factory_reset()` is the one operation no lock makes safe, hence the mandatory reboot.

### Memory

- **The document** is at most 64 KB (`SLATE_CONFIG_MAX_BYTES`), checked in `slate_config_parse()`, `slate_store_config_write()` and `slate_store_config_read()`.
- **Parsing** holds the input copy, the cJSON tree (allocated through `main`'s cJSON hooks, PSRAM first) and the model at once; the copy and the tree are freed before `slate_config_parse()` returns. Every model and view allocation prefers PSRAM and falls back to internal RAM (`heap_caps_*_prefer()`).
- **The runtime** keeps one clone of the model, shared by the visible tree, and builds only the visible page. During a replacement the old and the new tree exist together until `activate_tree()` destroys the old one.
- **Bindings**: at most `SLATE_STATE_MAX_RESOURCES` (256) distinct pairs per document; a provider id is at most `SLATE_PROVIDER_ID_MAX` (15) bytes and a resource id at most `SLATE_RESOURCE_ID_MAX` (63).
- **LVGL objects** come from LVGL's own pool, 2 MB in PSRAM (`CONFIG_LV_MEM_SIZE_KILOBYTES=2048` in `firmware/sdkconfig.defaults`); the budget and what a page costs are in [DESIGN.md §6.2](../DESIGN.md#62-memory-budget).

## Schema

The format is [`CONFIGURATION.md`](../CONFIGURATION.md). The in-memory model `slate_config_t` (`slate_config.h`) mirrors it: `schema`, `theme`, `home_page`, `settings` (`slate_config_settings_t`, with a `has_*` bit per number or boolean), `has_bar` with `bar_items` (`slate_config_bar_item_t`: `type`, `item_type`, `component`, `provider`, `resource`, `label`, `slot`, `span`), and `pages` (`slate_config_page_t`: `id`, `title`, `tiles`). A `slate_config_tile_t` carries `id`, `type`, `label`, `icon`, `component`, `column`, `row`, `width`, `height` and `bindings`: one for every known component but `scene`, one to five for `scene`, none for an unknown type. All strings are owned and freed by `slate_config_free()`.

`SLATE_CONFIG_SCHEMA_MAX` (1) is the newest schema this firmware renders. `SLATE_CONFIG_SCHEMA_MIN` (1) is the oldest schema a panel must support before this firmware may be installed; `tools/ota/manifest.py` reads it from the header ([updates](updates-technical.md)). A document with another schema is handled as [DESIGN.md §3.4](../DESIGN.md#34-migration) says.

## Interfaces

`slate_config.h`:

- `slate_config_parse(json, len, &out, &report)`: returns `SLATE_CONFIG_PARSE_OK`, `_EMPTY_BODY`, `_INVALID_JSON`, `_TOO_LARGE`, `_OUT_OF_MEMORY` or `_INVALID_CONFIG`. The input need not be NUL-terminated. Free `out` with `slate_config_free()` and the report with `slate_config_report_free()` in every case.
- `slate_config_report_json(&report)`: the `invalid_config` body as a cJSON tree the caller owns, or `NULL` unless the status is `_INVALID_CONFIG`.

`slate_ui.h`:

- `slate_ui_init()`: once, after the display and providers are ready. `ESP_ERR_INVALID_STATE` if already done or the display is not ready.
- `slate_ui_rebuild(config)`: activate a validated model; synchronous; the caller keeps ownership. `ESP_ERR_INVALID_STATE` before init, `ESP_ERR_INVALID_ARG` for `NULL`, `ESP_ERR_TIMEOUT` when the display queue stays full for 1 s, `ESP_ERR_NO_MEM` when the tree, the binding array or the semaphore cannot be allocated, or the error of `slate_state_bind()`. Any error leaves the current tree and subscriptions live.
- `slate_ui_restore_stored(&info)`: replace the screen with the stored document or the matching message screen.
- `slate_ui_ready()`, `slate_ui_mode_set(edit)`, `slate_ui_mode_restore_complete()`, `slate_ui_network_connected()`: above.
- `slate_ui_selftest()`: only with `SLATE_UI_SELFTEST`.

`slate_theme.h`: `slate_theme_default()`, `slate_theme_find(id)`, `slate_theme_count()` and `slate_theme_at(index)` (which `slate_api` uses to list the themes in `GET /info`), `slate_icon_find(name)`, `slate_diagnostic_palette()`.

`slate_store.h`, the part the dashboard uses: `SLATE_FS_BASE_PATH`, `SLATE_CONFIG_PATH`, `SLATE_CONFIG_MAX_BYTES`, `slate_store_init()`, `slate_store_config_exists()`, `slate_store_config_read()`, `slate_store_config_write()`, `slate_store_config_erase()`, `slate_store_fs_usage()`, `slate_store_storage_was_reset()`, `slate_store_factory_reset()`, `slate_store_boot_count()`, and the generic NVS accessors `slate_store_str_set()`, `slate_store_str_get()`, `slate_store_str_size()`, `slate_store_u32_set()`, `slate_store_u32_get()` and `slate_store_erase()` over the `SLATE_KEY_*` names. The generic accessors refuse the secret keys with `ESP_ERR_INVALID_ARG`. Every function reports "not set" as `ESP_ERR_NOT_FOUND`, a buffer too small or a value over its limit as `ESP_ERR_INVALID_SIZE`, and a bad argument as `ESP_ERR_INVALID_ARG`. The rest of the header serves other features, which document it: the device token and the administrator PIN, which authenticate requests ([API.md](../API.md#base-and-authentication)) and are changed from [setup](setup-technical.md); External API keys ([providers](providers-technical.md)); the Home Assistant ([home-assistant](home-assistant-technical.md)) and Tuya ([tuya](tuya-technical.md)) credentials; the station credentials and addressing ([setup](setup-technical.md)); `upd_sched` ([updates](updates-technical.md)); and `bl_level` ([brightness](brightness-technical.md)).

## Configuration

None of the four components has a Kconfig option. What changes them:

| Knob | Default | Read by | Effect |
|---|---|---|---|
| `-DSLATE_UI_SELFTEST=1` | unset | `firmware/components/slate_ui/CMakeLists.txt`, `firmware/main/main.c` | compiles the runtime self-test and runs it about 3 s after boot |
| `-DSLATE_UI_LEAK_BYTES=<n>` | unset | `firmware/components/slate_ui/CMakeLists.txt` | negative control: leaks `n` bytes of LVGL heap for every tile built, so the self-test must fail. CMake refuses it without `SLATE_UI_SELFTEST` |
| `-DSLATE_STORE_SELFTEST=1` | unset | `firmware/main/main.c` | runs the store's round-trip check at boot |
| `joltwallet/littlefs` | `==1.22.3` | `slate_store/idf_component.yml` | the on-disk format of the dashboard's partition |
| `lvgl/lvgl` | `9.5.0` | `slate_theme/idf_component.yml` | the LVGL the fonts are compiled for |
| `settings` in the document | all optional | `slate_ui` at activation | `timezone` goes to `slate_time` (`UTC` when absent); the brightness and screen-off settings go to `slate_brightness` |

How to build and run a self-test is in [the testing guide](../guides/testing.md#firmware-self-tests).

## Failure modes

**On the screen.** `restore_stored()` shows these when it cannot show a dashboard; every one clears the binding set.

| Title | Text | Cause |
|---|---|---|
| `NO DASHBOARD` | `Open the editor, create a dashboard, and publish it to this panel.` | `slate_store_config_read()` returned `ESP_ERR_NOT_FOUND`: no file, an empty file, or LittleFS not mounted |
| `CONFIGURATION ERROR` | `The stored dashboard could not be read. The device API remains available.` | any other read error: over 64 KB, `fopen()` or `fread()` failed, out of memory |
| `FIRMWARE UPDATE REQUIRED` | `Update Slate firmware, then reopen the editor.` | the stored document failed validation with `schema_too_new` |
| `CONFIGURATION ERROR` | `Open the editor to repair or replace the stored dashboard.` | the stored document failed to parse or validate for any other reason |
| `DASHBOARD ERROR` | `The dashboard could not be built. The device API remains available.` | `slate_ui_rebuild()` failed on a valid stored document |

With a station address the card adds `Open http://<ip>`, `Scan to open the editor` and the QR code. A tile with an unknown component shows `Unknown component` and its type; a placeholder shows `provider:resource`, and `Expected <kind>, got <kind>` when the kinds disagree.

**Through the API.** `slate_config_api` turns these outcomes into the codes [API.md](../API.md#get-put-and-validate-config) specifies:

| Code | Cause here |
|---|---|
| `empty_body`, `invalid_json`, `too_large`, `out_of_memory` | `slate_config_parse()` returned the matching request-level status |
| `invalid_config` | `SLATE_CONFIG_PARSE_INVALID_CONFIG`; the body is `slate_config_report_json()` |
| `out_of_memory` (from `PUT`) | `slate_ui_rebuild()` returned `ESP_ERR_NO_MEM` |
| `apply_failed` | any other `slate_ui_rebuild()` error: display not ready, queue full for 1 s, `slate_state_bind()` refused |
| `store_failed` | `slate_store_config_write()` failed after the rebuild; the new dashboard is on screen but RAM-only, kept as the transient document, so the `config_mode` task replaces it with the stored one the next time edit mode ends, or a reboot does. From `GET`, `slate_store_config_read()` failed with an error other than not-found or out-of-memory |

**In the log**, the WARN and ERROR lines an operator acts on, by cause:

- No or bad stored dashboard (`slate_ui`): `no stored dashboard configuration`; `stored configuration unreadable: <err>`; `stored configuration rejected: <status>`, with ` (newer schema)` appended for `schema_too_new` (status is the `slate_config_parse_status_t` number: 1 empty, 2 invalid JSON, 3 too large, 4 out of memory, 5 invalid configuration); `stored dashboard activation failed: <err>`. From `store`: `stored configuration is <n> B, over the 64 KB limit`.
- Settings refused at activation (`slate_ui`): `timezone <zone> unavailable: <err> — keeping the previous timezone`; `brightness settings unavailable: <err>`.
- Storage lost or unusable (`store`): `NVS unusable (<err>) — erasing`; `erasing NVS: <err>`; `NVS unavailable: <err>`; `LittleFS did not mount (<err>) and this device had a filesystem — reformatting, the stored configuration is lost`; `mounting LittleFS: <err>`; `recording the filesystem marker: <err>`; `reading boot count: <err>`; `writing boot count: <err>`; `reading External API keys: <err> — treating them as absent`; `stored device token has unexpected length — minting a new one`; `reading device token: <err> — minting a new one`; `persisting device token: <err>`; `persisting reissued token: <err>`; `esp_read_mac: <err>`. `main` adds `storage was reset during boot — stored configuration and credentials are gone`.
- Factory reset (`store`): `factory reset`; `factory reset, <step>: <err>` for each failed step; `factory reset complete — the device must be rebooted`.
- A touch the action bus refused (`slate_light`, `slate_cover`): `<provider>:<resource> <action> refused: <err>`; (`slate_scene`): `<provider>:<resource> activate refused: <err>`.
- Navigation (`slate_ui`): `page gesture ignored: <err>`, when the next page could not be built (`ESP_ERR_NO_MEM`) or the gesture belonged to a tree that is no longer active (`ESP_ERR_INVALID_STATE`).
- Message screen refresh (`slate_ui`): `refreshing editor address: <err>`.
- From the caller `config_api`: `dashboard activation failed: <err>`; `persisting active dashboard failed: <err>`; `restoring persisted dashboard failed: <err>`. From `main`: `UI runtime degraded: <err> — keeping the current screen`.

**At build time** (`slate_theme/CMakeLists.txt`): `Missing generated Slate font <path>. Run tools/fonts/generate.sh from the repository root.` and `Missing generated Slate icon header <path>. Run tools/fonts/generate.sh from the repository root.` `slate_ui/CMakeLists.txt`: `SLATE_UI_LEAK_BYTES is a self-test-only negative control`.

## Tests

There are no host tests for these components; everything below runs on a panel.

- **`SLATE_UI_SELFTEST`** (`firmware/components/slate_ui/slate_ui.c`, `slate_ui_selftest()`), compiled by CI. It registers a fixture provider next to `direct` and checks: both themes registered with `midnight` as default, exact palettes, and identical geometry and typography; 500 varied rebuilds after a warm-up, with LVGL free heap, live allocation count and fragmentation returning to their baseline and no downward trend in free heap; exact tile coordinates on the grid; the legacy bar, the configured bar's twelve 64 px slots, unknown and empty bars, the page counter, badges by provider status, bound bar items (reading, dot colour, dash when unavailable, a reading stepping down instead of clipping) and the bar's validation errors through `slate_config_parse()`; sensor precision, type scale, icons by category and override, and every placeholder; light layouts, slider touch targets, optimistic toggle, brightness and colour temperature confirmed by snapshots, a failed action reverting; cover layouts, 48 px buttons, motion and stop; scene buttons, their independent actions and the success flash; swipes in both directions, no wrap, hidden pages having no live views, and a replacement keeping a surviving page or falling back to `home_page`; the message card's address row. It ends with `selftest: <n> check(s), <m> failure(s)`. Building it with `SLATE_UI_LEAK_BYTES` must make the heap checks fail.
- **`SLATE_CONFIG_API_SELFTEST`** (`firmware/components/slate_config_api/slate_config_api.c`), compiled by CI, parses fixtures through `slate_config_parse()`: scene binding counts per size, scene size and binding errors reported together, and the cover sizes accepted and refused.
- **`SLATE_STATE_SELFTEST`** (`firmware/components/slate_state/slate_state.c`), compiled by CI, holds the store's half of the 256-distinct-pairs agreement with `remember_binding()`.
- **`SLATE_STORE_SELFTEST`** (`store_selftest()` in `firmware/main/main.c`) checks the configuration round-trip across a reflash, the 64 KB and empty-write refusals, and the device token. No CI build compiles it.

Invariants these components rely on: [4 and 5](../invariants.md) (one store entry per pair; a refused binding set leaves the active one, which is what keeps a failed rebuild harmless), [1](../invariants.md) (refused capabilities never reach an adapter) and [9](../invariants.md) (a bound bar item takes at least two slots and a scene is never a bar item). Rule 9 is enforced by the editor's test `editor/tests/bar.test.ts`; `validate_bar()` implements the same rule in the firmware, and no test compares the two.

Not covered by any test: the request-level refusals of `slate_config_parse()` (invalid UTF-8, NUL bytes, trailing data, oversize); the message screens other than the address row, and `restore_stored()`'s paths for a missing, invalid or newer stored document; edit mode, the action state machine in `slate_component.c` and the `EDIT MODE` label; `slate_ui_network_connected()`; the store's recovery paths (NVS erase, reformat, the `fs_ready` marker, the leftover `config.tmp`) and `slate_store_factory_reset()`; the `minimal-light` palette on a real panel beyond its token values.

## See also

- [Dashboard user document](dashboard-user.md).
- [`CONFIGURATION.md`](../CONFIGURATION.md): the format and its validation codes.
- [`API.md`](../API.md#get-put-and-validate-config): the `/config` routes, transient previews and edit mode.
- [Providers technical document](providers-technical.md): `slate_state` presentations and `slate_action` phases.
- [Panel technical document](panel-technical.md): boot order, `slate_display` and its task.
- [Brightness technical document](brightness-technical.md): what the brightness settings do.
- [DESIGN.md §6.4](../DESIGN.md#64-ui-lifecycle), [§6.5](../DESIGN.md#65-modes), [§7](../DESIGN.md#7-component-library), [§8](../DESIGN.md#8-theming).
- [Testing guide](../guides/testing.md#firmware-self-tests).
