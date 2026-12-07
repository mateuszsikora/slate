# Editor: technical

How the browser editor is built, how it gets into the firmware image and onto the panel's LittleFS, how the panel serves it, and how the React application in `editor/` reaches the panel, edits a configuration and sends it. The editor is a client of the public device API and nothing more ([ADR-4](../decisions/architecture.md#adr-4-the-device-api-is-a-public-contract)); the reasoning for its shape is in [DESIGN.md §10](../DESIGN.md#10-editor). The Home Assistant catalog (`editor/src/lib/ha.ts`) is in [home-assistant-technical.md](home-assistant-technical.md), the update panel (`editor/src/lib/update.ts`, `editor/src/ui/UpdatePanel.tsx`) in [updates-technical.md](updates-technical.md), and the generated time zone list (`editor/src/generated/`) in [panel-technical.md](panel-technical.md).

## Data flow

### From source to the panel's `GET /`

1. `tools/editor/build.sh` runs `npm ci` in `editor/` (`npm install` when there is no lock file), then `npm run build`, which is `tsc --noEmit && vite build`. `editor/vite.config.ts` uses `@vitejs/plugin-react` and `vite-plugin-singlefile` with `cssCodeSplit: false` and target `es2022`, so the output is one file, `editor/dist/index.html`, with the JavaScript and CSS inlined. The favicon is an inline SVG data URI in `editor/index.html`. `editor/dist/` is not committed.
2. `firmware/components/slate_editor/CMakeLists.txt` stops the configure step when `editor/dist/index.html` is missing. Otherwise an `add_custom_command` runs `firmware/cmake/gzip.cmake` (`gzip -9 -n`, so the bytes are reproducible) into `editor.html.gz` in the component's build directory, and `target_add_binary_data` links it into the image as `_binary_editor_html_gz_start` and `_binary_editor_html_gz_end`.
3. At boot `firmware/main/main.c` calls `slate_editor_init()` after `slate_setup_init()`. It hashes the linked bundle with `mbedtls_sha256` (`bundle_hash`), then `seed()`:
   - creates `/slate/www` (`SLATE_FS_BASE_PATH "/www"`); an existing directory is the normal case;
   - `stored_bundle_is_current()` is true when `/slate/www/index.html.gz` has exactly the linked bundle's size and `/slate/www/index.sha256` holds the linked bundle's hash;
   - otherwise `write_through_temporary()` writes the bundle to `index.html.gz.new` and renames it over `index.html.gz`, then writes the stamp the same way. A failure leaves either the old pair or the new bundle behind the old stamp, and the next boot writes again.
   - `s_from_file` records whether the file is current. Any failure leaves it false, and the editor is served from the image.
4. `slate_editor_init()` registers `page_handler` with `slate_api_register_root(SLATE_API_ROOT_EDITOR, …)`. `slate_api`'s `root_dispatch` serves `GET /` from the setup page's handler on the setup access point and from this one on every other interface, without a device token and with `slate_api`'s common headers, `Cache-Control: no-store` among them.
5. `page_handler` sets `Content-Type: text/html; charset=utf-8` and `Content-Encoding: gzip` unconditionally. With `s_from_file` it streams the file in `CHUNK_BYTES` (2048 B) chunks (`send_from_file`). A file that cannot be opened or read before the first chunk, or a failed buffer allocation, falls back to sending the linked copy; a read error after the first chunk drops the connection, because the response is already committed.

The stamp is the hash of the bundle the file was written from, not of the file, so a file somebody else writes is kept until the image's bundle changes, provided it has the same size as the linked bundle; a replacement of any other size fails `stored_bundle_is_current()` and is overwritten on the next boot.

### Starting a session

`App` (`editor/src/App.tsx`) holds every piece of session, connection and draft state; the `ui/` components receive values and callbacks and keep only local view state. A `phase` of `starting`, `unlock`, `ready` or `unreachable` picks the view.

1. `open()` calls `loadInfo()`, an unauthenticated `GET /info` through `DeviceClient.info()`. Any failure sets `unreachable`.
2. `info.authentication === 'pin'` shows `Unlock`; otherwise `startSession()` runs at once. `Unlock` accepts 4 to 12 digits.
3. `startSession(pin?)` calls `POST /session`, then `GET /status` with the returned token, and only then stores the token and sets `ready`. A 401 or 429 returns to `unlock` with a message; anything else sets `unreachable`. The token lives in React state only: never in storage or a URL.
4. With `ready`, three effects start: a `DeviceSocket`, a `GET /status` poll every `STATUS_POLL_MS`, and one `GET /config` passed to `acceptDeviceConfig()`, which sets both `draft` and `persistedConfig` and clears `dirty`. A 404 from `GET /config` is `null`, which shows `Build your first page`.

`lock()` sends mode `normal`, stops the socket and drops the token and every piece of draft state. `factoryReset()`, after `POST /factory_reset`, stops the socket without sending mode `normal`, drops the same state and also `info`, and ends in `unreachable`.

### The WebSocket

`DeviceSocket` (`editor/src/lib/socket.ts`) opens `/api/v1/ws` on the page's origin (`wss:` under `https:`), sends `{"type":"auth","token":…}` on open, and closes the socket if it is not `online` after `AUTH_TIMEOUT_MS`. On `auth_ok` it resets the backoff, reports `online`, pings every `PING_INTERVAL_MS` and re-sends the mode it was last asked for. `auth_invalid` reports `unauthorized` and stops for good. Any other close reports `offline` and retries after the next step of `BACKOFF_MS`. `status`, `log` and `reloaded` frames go to the handlers; frames of any other type, non-text frames and unparseable frames are ignored. The frames themselves are in [API.md](../API.md#websocket).

`App` reacts to the connection:

- `unauthorized`: drops the token; with a PIN it shows `Unlock` with `The session ended. Enter the administrator PIN again.`, otherwise it runs `open()` again.
- anything but `online`: sets the mode to `normal`, including the socket's remembered mode, so a reconnect cannot put the panel back into edit mode behind the interface, and marks a dirty draft as waiting.
- `log` frames are appended to `logs`, capped at `LOG_LIMIT` lines.
- `status` frames replace `heartbeat`; the provider list shown everywhere is the heartbeat's when there is one and `GET /status`'s otherwise. `integrationChanged()` clears the heartbeat and re-reads `GET /status` after an integration is connected or disconnected.
- `reloaded` re-reads `GET /config` into `acceptDeviceConfig()`, unless the draft is dirty.
- `pagehide` and the effect's cleanup send mode `normal`.

### Editing a draft

Every edit replaces `draft` immutably through `changeDraft()`, which sets `dirty`. The editor checks a draft locally only where a mistake would otherwise reach the panel as a confusing refusal; the panel validates every document it receives and its codes are the contract.

- **Grid**: `editor/src/lib/editor.ts`. `tileFits()` refuses a tile outside the `GRID_COLUMNS` × `GRID_ROWS` (4 × 3) grid or overlapping another; `Workspace` refuses a move or resize that does not fit and places a new tile at `firstFreePosition()` when the requested cell does not fit. `COMPONENTS` lists each component's title, description, supported sizes and default size, and must agree with [the configuration reference](../CONFIGURATION.md#components). `nextTileId()` returns `<type>-<n>`, unique across all pages. `withSize()` turns a scene resized to four columns into `bindings` with at least two entries and collapses `bindings` back to `binding` for any other size. A new tile binds to the first listed provider, or `direct`, with an empty resource.
- **System bar**: `editor/src/lib/bar.ts`. `barErrors()` phrases the panel's bar rules (`BAR_SLOT_COUNT` of 12, `BAR_BOUND_MIN_SPAN` of 2 for `sensor`, `light` and `cover` items, no `scene`) for `BarEditor` to list. It does not block publishing. `retype()` keeps geometry when an item changes type, drops the fields the new type has no meaning for, and gives a newly bound item a span of at least two slots (a wider one is kept, up to 12) and a slot that keeps it inside the bar; a non-integer span or slot, NaN included, becomes 2 or 0 first. This is [invariant 9](../invariants.md). `firstFreeSlot()` finds space for `Add item`.
- **Settings**: `editor/src/lib/settings.ts`. `withTimezone()` replaces or deletes `settings.timezone` and copies every other key of `settings` unchanged ([invariant 7](../invariants.md)); `SettingsDialog` offers exactly `TIMEZONES` ([invariant 6](../invariants.md)).
- **Pages**: `createDashboard()` starts `{schema: 1, theme: <first of info.themes, else midnight>, home_page: "home"}` with one page `home`; `addPage()` adds `page-<n>`; `Workspace` refuses to delete the last page.
- **Resources**: `ResourcePicker` (`editor/src/ui/ResourcePicker.tsx`) serves both the inspector and bound bar items. It loads `DeviceClient.resources(provider)` whenever the provider changes, filters by the component kinds the consumer can render, by area and by a search string, and shows at most 80 results. For `tuya` it asks again while the catalog is `loading` or `empty`, after the waits `catalogPollDelay()` in `lib/providers.ts` gives (0.5 s, 1 s, then every 2 s), for up to `CATALOG_LOADING_LIMIT_MS` (60 s); any other provider is asked once. For `ha`, `resources()` goes through the staged catalog in `lib/ha.ts`; for every other provider it reads `GET /resources?provider=<id>` through `normalizeResourceCatalog()`, which treats a missing `catalog_state` as `ready` and throws `malformed_catalog` for anything else that is not one of the four states ([invariant 12](../invariants.md)).

### Sending a draft

- **Preview.** While `mode` is `edit`, the socket is `online` and the draft is dirty, an effect sends `PUT /config?transient=1` 300 ms after the last change. Each send takes a number from `previewSequence`; leaving edit mode, discarding, locking and accepting a configuration also advance it, so a response that arrives after any of these changes nothing. The panel discards a transient document when it leaves edit mode.
- **Publish.** `publishDraft()` sends the draft with `PUT /config` and, on `204`, makes it the persisted configuration through `acceptDeviceConfig()`. It does not call `POST /config/validate` first; a refusal is shown through `previewError()`.
- **Discard.** `discardDraft()` sets mode `normal` and calls `acceptDeviceConfig(persistedConfig)`.
- **Leaving.** A `beforeunload` listener is installed while the draft is dirty.

### Import and export

`ConfigTransfer` (`editor/src/ui/ConfigTransfer.tsx`) exports `JSON.stringify(draft, null, 2)` plus a newline as `<safeFilename(device name)>-config.json`. An import goes through `readImportedFile()`: a file over `CONFIG_MAX_BYTES` is refused before it is read, the bytes are decoded with a fatal UTF-8 `TextDecoder` that keeps a byte-order mark, and the text must parse as JSON. The exact text, not a re-serialisation, then goes to `POST /config/validate`, and only an explicit `Publish imported configuration` sends the same text with `PUT /config`. A validation refusal's `config_errors` and `tile_errors` are turned into one line each through `VALIDATION_MESSAGES`.

### Finding a moved panel

`editor/src/lib/discovery.ts`: `servedByDevice()` is false on `localhost`, `127.0.0.1` and `[::1]`, so `npm run dev` never moves. `App` computes `fallbackName` once per render: `info.name` when it is known, nothing is dirty, the page is served by the panel and is not already at `http://<name>.local`, and `null` otherwise. The "not answering" page reads the same value, so it says it is trying that address only when it is. When `fallbackName` is set and either the phase is `unreachable` or the session is `ready` with the socket `offline`, `App` waits 5 s, then `deviceAnswersAt(mdnsOrigin(name), name)` fetches `GET /info` from `http://<name>.local` with a 4 s timeout and requires the same `name`; a probe that finds nothing is repeated 10 s later for as long as the conditions hold. On a match the page shows `Unreachable` with the new origin and calls `window.location.assign()`. The new page starts its own session, which asks for the PIN again on a panel that has one, and the moving page says so. Why the panel advertises that name is in [DESIGN.md §4.3](../DESIGN.md#43-authentication).

## Schema

The configuration document is specified in [CONFIGURATION.md](../CONFIGURATION.md) and every payload in [API.md](../API.md); the interfaces in `editor/src/lib/api.ts` (`Config`, `Page`, `Tile`, `BarItem`, `Binding`, `DeviceInfo`, `DeviceStatus`, `Resource`, `ResourceCatalog` and the rest) mirror them and add nothing.

On the panel's LittleFS, under `/slate/www`:

| File | Content |
|---|---|
| `index.html.gz` | the gzipped bundle, byte for byte the linked `editor.html.gz` when seeded by the firmware |
| `index.sha256` | 64 lowercase hex characters: the SHA-256 of the linked bundle the file was written from, no newline |
| `index.html.gz.new`, `index.sha256.new` | temporaries of `write_through_temporary()`, renamed over their targets on success and unlinked on failure |

## Interfaces

### Firmware

- `esp_err_t slate_editor_init(void)` (`firmware/components/slate_editor/include/slate_editor.h`): call after `slate_api_init()` and `slate_store_init()`. Storage failures are logged and never returned; the result is that of `slate_api_register_root()`.
- `GET /`: the bundle, gzipped, on every interface but the setup access point; no authentication.

### `DeviceClient` (`editor/src/lib/api.ts`)

Every request goes to `/api/v1` on the page's origin (`ClientOptions.origin`, empty by default), with `Authorization: Bearer <token>` except on `info()` and `session()`, `cache: 'no-store'`, and a timeout. A failure becomes an `ApiError` with the HTTP status, the body's `error` code (`unknown` when there is none) and the body; a request that never got a response is status 0, code `unreachable`.

| Method | Request | Timeout |
|---|---|---|
| `info()` | `GET /info` | 5 s |
| `session(pin?)` | `POST /session` | 5 s |
| `status()` | `GET /status` | 5 s |
| `config()` | `GET /config`; `null` on 404 | 5 s |
| `validateConfig(document)` | `POST /config/validate` | 5 s |
| `publishConfig(document)` | `PUT /config` | 5 s |
| `previewConfig(document)` | `PUT /config?transient=1` | 5 s |
| `setMode(mode)` | `POST /mode`; the editor itself uses the WebSocket | 5 s |
| `identify()` | `POST /identify` | 5 s |
| `factoryReset()` | `POST /factory_reset` | 30 s |
| `resources(provider)` | `GET /resources?provider=<id>`, or the `ha` catalog | 5 s per request |
| `haConfiguration()`, `discoverHomeAssistant()` | `GET /ha`, `GET /ha/discover` | 5 s |
| `configureHomeAssistant(url, token)` | `POST /ha` | 20 s |
| `disconnectHomeAssistant()` | `DELETE /ha`, which waits behind a credential test running and one waiting | 40 s |
| `tuyaConfiguration()` | `GET /tuya` | 5 s |
| `configureTuya(region, accessId, secret, uid)` | `POST /tuya` | 25 s |
| `disconnectTuya()` | `DELETE /tuya` | 15 s |
| `integrationKeys()`, `createIntegrationKey(name)`, `revokeIntegrationKey(id)` | `GET`, `POST`, `DELETE /integration-keys` | 5 s |
| `update()`, `checkForUpdate()`, `installUpdate(version)`, `setUpdateSchedule(scheduled)` | see [updates-technical.md](updates-technical.md) | 5 s |

### Other modules

- `DeviceSocket(origin, token, handlers)` with `start()`, `stop()` and `setMode(mode)`; `SocketHandlers` has `onState`, `onStatus`, `onLog` and `onReloaded`. `ConnectionState` is `connecting`, `online`, `offline` or `unauthorized`.
- `editor/src/lib/providers.ts`: `providerLabel(id)` names `direct` `External API`, `ha` `Home Assistant`, `shelly` `Shelly`, `onkyo` `Onkyo` and `tuya` `Tuya`, and any other id as itself (the panel's badges use the same names, `provider_display_name()` in `slate_ui`); `providerReason(reason)` phrases a Tuya provider reason; `catalogPollDelay(attempt, elapsedMs)` gives the picker's next wait while a Tuya catalog is loading, or `null` once `CATALOG_LOADING_LIMIT_MS` is spent.
- `editor/src/ui/`: `TopBar`, `Workspace` (which lays out `BarEditor`, `ComponentLibrary`, `DashboardGrid`, `Inspector` and `ConfigTransfer`), `DevicePanel`, `LogPanel`, `SettingsDialog`, `IntegrationsDialog`, `Unlock` and `Unreachable`. The library hands a component to the grid as drag data of type `application/x-slate-component`.

### Commands

In `editor/`: `npm run dev` (Vite's development server), `npm run build` (type check and bundle), `npm run check` (type check only), `npm test` (`node --test tests/*.test.ts`). From anywhere: `tools/editor/build.sh`. Toolchain versions are in [development.md](../guides/development.md#toolchains).

## Configuration

**The bundle budget.** The firmware build fails when the gzipped bundle exceeds 409600 bytes (400 KB, the budget of [DESIGN.md §10](../DESIGN.md#10-editor)). `firmware/components/slate_editor/CMakeLists.txt` passes `BUDGET=409600` and `LABEL=editor bundle` to `firmware/cmake/gzip.cmake`, which prints `Slate editor bundle: <packed> B gzipped from <plain> B, <percent> % of the 409600 B budget` on every build that recompresses the bundle and stops with a fatal error above the budget. The `editor` job in CI compresses the bundle the same way and only reports its size in the job summary; it does not fail on it.

**The development server.** `npm run dev` in `editor/` serves the editor from your machine and proxies `/api`, WebSocket included, to `http://$SLATE_DEVICE`, defaulting to `slate.local` when `SLATE_DEVICE` is not set (`editor/vite.config.ts`). A panel answers at `slate-<mac6>.local`, so the default is a placeholder: set `SLATE_DEVICE` to the panel's address or name, for example `SLATE_DEVICE=192.168.1.42 npm run dev`. `SLATE_DEVICE` is the only environment variable the editor reads, and only `vite.config.ts` reads it.

`slate_editor` has no Kconfig option. The editor's timings are constants in its source:

| Constant | Value | Where | What |
|---|---|---|---|
| `DEFAULT_TIMEOUT_MS` | 5000 | `lib/api.ts` | an API request; the longer per-request timeouts are in the table above |
| `HA_CATALOG_REFRESH_MS` | 300000 | `lib/api.ts` | age after which a cached Home Assistant catalog is refreshed in the background |
| `BACKOFF_MS` | 1, 2, 4, 8, 15, 30 s | `lib/socket.ts` | WebSocket reconnect delays, the last repeated |
| `PING_INTERVAL_MS` | 20000 | `lib/socket.ts` | client ping, inside the panel's 60 s edit-mode window |
| `AUTH_TIMEOUT_MS` | 6000 | `lib/socket.ts` | give up on a socket that has not authenticated |
| `STATUS_POLL_MS` | 30000 | `App.tsx` | `GET /status` poll |
| `CATALOG_LOADING_LIMIT_MS` | 60000 | `lib/providers.ts` | how long the picker keeps asking while a Tuya catalog is `loading` or `empty` |
| `LOG_LIMIT` | 400 | `App.tsx` | log lines kept in the browser |
| (inline) | 300 ms | `App.tsx` | preview debounce |
| (inline) | 5000 ms, 4000 ms | `App.tsx`, `lib/discovery.ts` | wait before probing the mDNS name, and the probe's timeout |
| `CONFIG_MAX_BYTES` | 65536 | `ui/ConfigTransfer.tsx` | largest file an import reads |
| `CHUNK_BYTES` | 2048 | `slate_editor.c` | block size when serving from LittleFS |

## Failure modes

### Building

| Message | Cause |
|---|---|
| ``Missing editor bundle <path>/editor/dist/index.html. Run tools/editor/build.sh from the repository root (it needs Node), or fetch the `editor` artifact from CI.`` | the firmware was configured before the bundle was built |
| `the editor bundle is <packed> B gzipped, over its 409600 B budget` | the bundle outgrew the budget |
| `gzip.cmake: gzip was not found on PATH` | no `gzip` on the build machine |
| `gzip.cmake: compressing <path> failed (<result>)` | `gzip` exited non-zero |
| a TypeScript error from `npm run build` | `tsc --noEmit` failed; `vite build` does not run |

### The panel's log

| Line | Cause and effect |
|---|---|
| WARN `no /slate/www on the filesystem; serving the editor from the image` | the directory could not be created or found, usually an unmounted LittleFS |
| WARN `storing the editor bundle failed (<esp_err>); serving it from the image` | the partition is full or unwritable; the next boot tries again |
| WARN `the editor bundle could not be hashed; serving it from the image` | `mbedtls_sha256` failed; nothing is seeded |
| WARN `/slate/www/index.html.gz unreadable (<esp_err>); answering from the image` | the file vanished or memory ran out after boot; this request is served from the image |
| ERROR `reading /slate/www/index.html.gz failed mid-response` | a read failed after the first chunk; the connection is dropped and the browser gets a truncated page |
| ERROR `editor unavailable: <esp_err> — the API is unaffected` (tag `slate`) | `slate_api_register_root()` failed; `GET /` answers `404` `not_found` off the setup access point |

On success the log has INFO `seeded <n> B onto LittleFS in <ms> ms` on a boot that wrote the file, and `editor is <n> B gzipped, served from LittleFS|the image (build <first 8 hex of the hash>)` on every boot.

### In the editor

Session and connection, from `App.tsx`, `Unlock.tsx`, `Unreachable.tsx`, `TopBar.tsx` and `LogPanel.tsx`:

| Message | Cause |
|---|---|
| `That PIN is not correct.` | `POST /session` answered 401 |
| `Too many attempts. Wait 30 seconds and try again.` | `POST /session` answered 429 |
| `The session ended. Enter the administrator PIN again.` | the socket got `auth_invalid` on a PIN-protected panel |
| `The panel is not answering` | `GET /info` failed, `POST /session` or the `GET /status` after it failed with anything but 401 or 429, or a factory reset completed. The note says the page is trying `<name>.local` only when `fallbackName` in `App.tsx`, which also gates the mDNS fallback effect, is set; otherwise it says to check that the panel is on |
| `Found it — moving over` | the panel answered at its mDNS name; the page is moving |
| `Connecting`, `Connected`, `Offline`, `Session ended` | the connection indicator's tooltip for each `ConnectionState` |
| `Waiting for the panel…` | the log is empty and the socket is not `online` |

Preview and publish, from `previewError()` and the preview effect in `App.tsx`:

| Message | Cause |
|---|---|
| `Preview is paused. Enter preview mode to update the panel.` | the draft is dirty and the mode is `normal` |
| `The panel is offline; the draft remains in this browser.` | edit mode, but the socket is not `online`. Does not occur: `onState` forces mode `normal` whenever the socket leaves `online`, and `TopBar` disables the mode toggle until it is `online` again |
| `Connection lost; the draft remains in this browser.` | the socket left `online` with a dirty draft. Set by `onState`, then replaced at once by `Preview is paused. Enter preview mode to update the panel.` when the preview effect reruns with mode `normal` |
| `The draft is not valid yet (<code>).` | `invalid_config` with a `config_errors` entry; its first code |
| `Tile <id> is not valid yet (<code>).`, `Tile <id> is not valid yet.` | `invalid_config` with only `tile_errors` |
| `Enter preview mode before sending live changes.` | `edit_mode_required` |
| `The panel did not answer; the draft remains in this browser.` | the request got no response |
| `The panel rejected the preview (<code>).` | any other `ApiError`, publish included |
| `The panel could not apply the preview.` | an error that is not an `ApiError` |

Grid and bar, from `Workspace.tsx` and `lib/bar.ts`: `That size or position overlaps another tile or leaves the grid.` (`tileFits()` refused a move or resize), `There is no <w>×<h> space left.` (`firstFreePosition()` found none), `A dashboard must keep at least one page` (the disabled `Delete page` button's tooltip), and the seven `barErrors()` sentences listed in [editor-user.md](editor-user.md#edit-the-system-bar).

Import and publish of a file, from `ConfigTransfer.tsx`. The summary is `Import failed. The running configuration was not changed.` for a refused file or validation and `Publishing did not complete cleanly. Check the panel before retrying.` for a refused publish, followed by one or more of:

| Message | Cause |
|---|---|
| `The document exceeds the 64 KB configuration limit.` | the file is over `CONFIG_MAX_BYTES`, or the panel answered `too_large` |
| `The file could not be read.` | `File.arrayBuffer()` failed |
| `The document must be valid UTF-8.` | the fatal decoder threw |
| `Invalid JSON: <SyntaxError message>` | `JSON.parse` threw |
| `The document is empty.` | `empty_body` |
| `The panel could not parse the document as UTF-8 JSON.` | `invalid_json` |
| `The panel did not answer. Try again when it is reachable.` | validation got no response |
| `The panel did not answer. The request may have reached it; inspect the running configuration before retrying.` | publish got no response |
| `The panel activated the document in memory but could not persist it. A reboot restores the previous stored configuration.` | `store_failed` |
| `<sentence> (<code>) at <path>`, prefixed `Tile <id>: ` for `tile_errors` | each validation issue; `<sentence>` comes from `VALIDATION_MESSAGES`, or `The configuration is invalid.` for a code it lacks |
| `The panel rejected the document (<code>).` | any other `ApiError` without issues |
| `The configuration could not be checked.`, `The configuration could not be published.` | an error that is not an `ApiError` |

`VALIDATION_MESSAGES` has a sentence for `schema_required`, `schema_invalid`, `schema_too_new`, `theme_required`, `theme_not_found`, `pages_required`, `duplicate_page_id`, `home_page_not_found`, `bar_required`, `bar_item_required`, `bar_slot_invalid`, `bar_span_invalid`, `bar_overlap`, `tile_id_required`, `duplicate_tile_id`, `invalid_position`, `invalid_size`, `tile_out_of_bounds`, `tile_overlap`, `binding_required`, `provider_required` and `resource_required`; the codes are specified in [CONFIGURATION.md](../CONFIGURATION.md#validation-errors).

Resource picker, from `ResourcePicker.tsx`:

| Message | Cause |
|---|---|
| `<Provider> is not configured on this panel yet. Open Integrations to connect it.` | `ha` or `tuya`: `provider_unconfigured`, or `provider_unavailable` while the provider's status is `unconfigured` (the Home Assistant catalog relay answers that way with no credentials stored) |
| `No <Provider> resource on the published dashboard is in use yet. Type its ID above and publish the dashboard. If you already have, check the ID: the panel ignores one it cannot read.` | any other provider (`shelly`, `onkyo`): the same causes. These providers drop a bound ID their `parse_resource()` rejects, so a dashboard whose only such binding is malformed leaves them `unconfigured` too |
| `The panel did not answer. Resource IDs can still be entered manually.` | no response; for `tuya`: `The panel did not answer. Tuya resources must be chosen from its catalog.` |
| `The <Provider> catalog is unavailable (<code>).` | any other `ApiError`, `malformed_catalog` included |
| `The <Provider> catalog could not be loaded.` | an error that is not an `ApiError` |
| `The <Provider> catalog refresh failed.` | `catalog_state` is `error` |
| `The <Provider> catalog is still loading. Try again in a moment.` | `catalog_state` still `loading` or `empty` when the 60 s of polling are spent for `tuya`, or after the first answer for any other provider |
| `No supported <Provider> resources were found.` | a `ready` catalog with no resources |
| `No External API resources have published state yet. Type an ID above, publish the dashboard, then send that resource to the panel.` | nothing matches, provider `direct` |
| `No matching <kind> resources. You can still type an ID above.` (`bindable` for several kinds; for `tuya`: `No matching supported <kind> resources.`) | nothing matches the filters |

Device panel, from `DevicePanel.tsx`: `The panel could not start the identify flash.` (`POST /identify` failed), `Factory reset did not complete. The panel may still reboot.` (`POST /factory_reset` failed or timed out after 30 s), and `Storage was reset during boot: the stored configuration and credentials are gone.` (`storage_reset` is true in `GET /status`).

Integrations, from `IntegrationsDialog.tsx`, any card: `The panel did not answer.` (`unreachable`), `Home Assistant settings could not be loaded.`, `Tuya settings could not be loaded.`, `External API keys could not be loaded.`, `Home Assistant could not be disconnected.`, `Tuya could not be disconnected.`, `The key could not be created.`, `The key could not be revoked.`, each followed by ` (<code>)` for an `ApiError`; `This panel already has four External API keys.` (`key_limit`); `Use a name between 1 and 32 characters.` (`name_invalid`). The Home Assistant card's own messages (`haError()`) are explained in [home-assistant-technical.md](home-assistant-technical.md), and the Tuya card's (`tuyaError()`) in [tuya-technical.md](tuya-technical.md).

## Tests

Host tests run with `npm test` in `editor/` ([testing.md](../guides/testing.md#editor-tests)):

- `editor/tests/bar.test.ts`: `firstFreeSlot()`, `barErrors()` and `retype()` in `lib/bar.ts`, including malformed geometry (NaN, huge spans). Enforces [invariant 9](../invariants.md).
- `editor/tests/settings.test.ts`: `withTimezone()` and `timezoneFor()` in `lib/settings.ts`, and that `TIMEZONES` is exactly the firmware's `slate_time_zones.inc`. Enforces [invariants 6 and 7](../invariants.md).
- `editor/tests/tuya.test.ts`: `normalizeResourceCatalog()` in `lib/api.ts`, and `providerReason()` and `catalogPollDelay()` in `lib/providers.ts`. Enforces [invariant 12](../invariants.md).
- `editor/tests/ha.test.ts` and `editor/tests/update.test.ts` cover `lib/ha.ts` and `lib/update.ts`, which other documents own.

CI's `editor` job runs `tools/editor/build.sh`, so a type error fails it, then `npm test`, then reports the gzipped size; the `firmware` jobs download its `editor` artifact and enforce the budget. `slate_editor` has no self-test, so CI compiles none for it.

Not covered by any test: `App.tsx` (session, preview sequencing, publish, discard, the mDNS move), `lib/socket.ts`, `lib/discovery.ts`, `lib/editor.ts` (`tileFits()`, `firstFreePosition()`, `withSize()`), the import pipeline and error mapping in `ConfigTransfer.tsx`, `DeviceClient`'s request and error handling, every component in `ui/`, and the whole of `slate_editor` (seeding, the stamp, the fallback to the image). There are no browser tests; these are verified by hand against a panel.

## See also

- [editor-user.md](editor-user.md): what the user sees.
- [DESIGN.md §10](../DESIGN.md#10-editor): why the editor is one file in the image and on LittleFS.
- [API.md](../API.md) and [CONFIGURATION.md](../CONFIGURATION.md): what the editor sends.
- [development.md](../guides/development.md#working-on-the-editor): working on the editor and building the firmware with it.
- [dashboard-technical.md](dashboard-technical.md), [providers-technical.md](providers-technical.md), [setup-technical.md](setup-technical.md): the panel side of what the editor configures.
