# Updates: technical

How firmware reaches a panel and how a bad image is taken back. Four paths share the two application slots `ota_0` and `ota_1` ([DESIGN.md §6.3](../DESIGN.md#63-partition-table)) and nothing else: the browser flashing page (`flasher/`, assembled by `tools/flasher/`), development OTA (`slate_ota`, driven by `tools/ota/upload.sh`), the release channel (`slate_update`, published by `tools/ota/manifest.py`, driven from the editor's `editor/src/ui/UpdatePanel.tsx`), and the boot health check that decides rollback for the second and third (`slate_ota`). The routes are specified in [API.md](../API.md#post-otaupload); the reasoning is [DESIGN.md §11](../DESIGN.md#11-ota-and-untethered-development); cutting a release is [development.md](../guides/development.md#releases). What a user sees is in [updates-user.md](updates-user.md).

## Data flow

### Development OTA

`slate_ota_init()` registers `POST /api/v1/ota/upload` with `SLATE_API_AUTH_DEVICE_TOKEN`; `app_main` (`firmware/main/main.c`) calls it after `slate_api_init()`. `upload_handler()` runs on the HTTP server's only task and holds it for the whole upload, so no other route answers meanwhile. It calls `receive_image()`, which does the steps below, between `slate_display_flash_write_begin()` and `slate_display_flash_write_end()`. For the whole upload the LVGL task runs at the idle priority, so the idle task on core 1 keeps running while flash is written ([panel-technical.md](panel-technical.md#while-an-application-image-is-written)).

1. `esp_ota_get_next_update_partition()` picks the inactive slot; none is `no_ota_partition`.
2. `req->content_len` is the image size. Zero (also what a chunked body arrives as) is `empty_body`; larger than the slot is `too_large`.
3. A 4096-byte buffer (`CHUNK_BYTES`), from PSRAM with an internal-RAM fallback, receives the first `SLATE_OTA_IMAGE_PREFIX_BYTES` (288: image header, first segment header, `esp_app_desc_t`). `slate_ota_image_prefix()` checks the image magic `0xE9`, `chip_id == CONFIG_IDF_FIRMWARE_CHIP_ID` and the app descriptor magic; a failure is `not_an_image`. The incoming and running versions are logged.
4. `esp_ota_begin(target, total, …)` erases only `total` bytes of the target slot. Every refusal before this call leaves both slots untouched; every one after it leaves the target slot blank.
5. The rest of the body streams through `esp_ota_write()`. `receive_some()` bounds the transfer by two wall-clock deadlines: `UPLOAD_STALL_US` (30 s with nothing received) and `UPLOAD_BUDGET_US` (300 s for the whole body). Either expiring is `truncated` and `esp_ota_abort()`.
6. `esp_ota_end()` validates the image (`invalid_image` on `ESP_ERR_OTA_VALIDATE_FAILED`), then `esp_ota_set_boot_partition()`, the last call before the answer: no failure changes what boots.
7. The handler answers `200 {"partition", "bytes", "version"}`, where `version` is read from the uploaded image, or `200 {}` if the JSON could not be allocated. `reboot_after_response()` arms a 500 ms `esp_timer` (`REBOOT_DELAY_MS`) that calls `esp_restart()`; if the timer cannot be created it restarts at once. The reboot happens whether or not the answer was sent.

`refuse_ota_error()` maps `esp_ota_*` failures: `ESP_ERR_OTA_VALIDATE_FAILED` → `400 invalid_image`, `ESP_ERR_OTA_ROLLBACK_INVALID_STATE` → `409 pending_verify` (ESP-IDF refuses `esp_ota_begin()` while the running image is unverified, before erasing anything), `ESP_ERR_NO_MEM` → `500 out_of_memory`, anything else → `500 ota_failed`.

`tools/ota/upload.sh` wraps the endpoint: it reads `firmware_version` from `GET /info`, checks bytes 0 and 12–13 of the image (`e9`, chip id `0900`), posts it with curl (`--data-binary`, `Expect:` emptied, `--max-time 300`, the token passed on stdin through `curl --config -` so it never appears in the process list), then polls `GET /info` once a second for `REBOOT_WAIT_S` (60 s) and compares `firmware_version` with the uploaded `version`.

### Boot health and rollback

`CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y` (`firmware/sdkconfig.defaults`) makes an image written by either OTA path boot once in `ESP_OTA_IMG_PENDING_VERIFY`. The bootloader treats any reset of a pending image as a failure and boots the previous slot.

`slate_ota_start_boot_health()` is called from `app_main` after the API and network have both attempted to start, regardless of their return values, so an image whose HTTP server or radio failed is still judged. It returns at once unless the running partition is pending verification; then it creates the `ota_health` task (4096 B stack, priority 4).

`boot_health_task()` loops until `HEALTH_DEADLINE_US`, 60 s measured from boot (`esp_timer_get_time()`), not from task creation. Each attempt:

1. `snapshot_health_endpoint()`, run through `esp_netif_tcpip_exec()`, copies the IPv4 address of `WIFI_STA_DEF` if it is up with an address, otherwise of `WIFI_AP_DEF` (the setup access point).
2. `info_answers()` opens a non-blocking socket to that address on port 80, sends `GET /api/v1/info HTTP/1.0`, and requires a `200` status line, a `Content-Length` header and the whole announced body within `HEALTH_IO_TIMEOUT_MS` (1000 ms).
3. On success inside the deadline, `esp_ota_mark_app_valid_cancel_rollback()` marks the image valid and the task ends. Otherwise it waits `HEALTH_RETRY_MS` (250 ms) and tries again.

When the deadline passes, `rollback_now()` calls `esp_ota_mark_app_invalid_rollback_and_reboot()`; if that returns, it calls `esp_restart()`, which the bootloader also treats as a failed pending image. A task that cannot be created triggers `rollback_now()` immediately. Provider connections and station connectivity are not part of the decision ([DESIGN.md §11.2](../DESIGN.md#112-rollback-belongs-to-the-same-step)).

A browser install writes `ota_data_initial.bin`, which makes `ota_0` the boot slot without a pending state, so it is not subject to this check.

### Release channel: the check

`slate_update_init()` registers the four routes of [API.md: Firmware updates](../API.md#firmware-updates), all with `SLATE_API_AUTH_DEVICE_TOKEN`. If `SLATE_UPDATE_MANIFEST_URL` is empty, or does not start with `https://`, it stops there: `has_channel` stays false, no task exists, `GET /update` answers with `manifest_url: null` and `scheduled: false`, and the three POSTs answer `503 no_channel`. Otherwise it reads the schedule setting with `load_scheduled()` (before starting the task, which runs at a higher priority than `app_main`) and starts the `slate_update` task (8192 B stack, priority 4).

State lives in the static `s_update`, behind a mutex: `state` (`update_state_t`: `UPDATE_IDLE`, `UPDATE_CHECKING`, `UPDATE_DOWNLOADING`, `UPDATE_INSTALLED`, reported as `idle`, `checking`, `downloading`, `installed`), `offered` and `offer` (`release_t`: `version`, `url`, `sha256`, `min_schema`), `error` (the last failure code), `checked_us`, `received`, `total`. All of it is in RAM: a reboot clears the offer and the error.

`update_task()` waits on its task notification for `JOB_CHECK`, `JOB_INSTALL` or `JOB_RESCHEDULE`, with a timeout computed by `us_to_ticks()` (64-bit arithmetic; `pdMS_TO_TICKS()` overflows for a day at 1000 Hz) up to `next_check_us`, or with no timeout while the schedule is off. The first due time is `FIRST_CHECK_DELAY_US` (60 s) after the task starts. A check runs when `JOB_CHECK` was posted or when the schedule is on and the due time has passed; `JOB_RESCHEDULE` only recomputes the wait. Every check sets the next due time from what it returns: `CHECK_PERIOD_US` (24 h) after success, `RETRY_PERIOD_US` (1 h) after a failure, `OFFLINE_RETRY_US` (5 min) when the station was not connected.

`check()`:

1. `slate_wifi_status()`; not connected is `offline`.
2. `fetch_manifest()` opens `SLATE_UPDATE_MANIFEST_URL` with `open_client()` (`esp_http_client`, `esp_crt_bundle_attach`, `HTTP_TIMEOUT_MS` 15 s, keep-alive off) through `open_with_redirects()`, which follows 301, 302, 303, 307 and 308 up to `MAX_REDIRECTS` (3), requires `https://` after every hop (`insecure_url`), maps 404 and 410 to `no_release`, and any other status or a connection failure to `unreachable`. A body announced larger than `MANIFEST_MAX_BYTES` (2048) is `manifest_invalid`; an empty or failed read is `unreachable`.
3. `parse_manifest()` requires the five fields with their types, a 64-digit hex `sha256`, `min_schema >= 1` and a non-empty `version` (`manifest_invalid`); `board == SLATE_API_MODEL_ID` (`board_mismatch`); `min_schema <= SLATE_CONFIG_SCHEMA_MAX` (`schema_too_new`); an `https://` `url` (`insecure_url`); and a `version` that `parse_version()` accepts (`manifest_invalid`).
4. `is_newer()` compares the manifest version with `esp_app_get_description()->version`. Both parse as `MAJOR.MINOR.PATCH` with an optional `-suffix`. A running version that does not parse (a `git describe` development build) is older than every release. With equal numbers, a release is newer than a prerelease; two prereleases of one version are never ordered, so neither is offered over the other.

A successful check sets `offered` to the result, records `checked_us` and clears `error`. A failed check sets `error` through `fail()`. It withdraws an existing offer only when the channel answered (`answered`: a 404/410, or a body that was read and failed to parse or match); a connection failure, a non-2xx status or a redirect off TLS keeps it.

### Release channel: the install

`install_handler()` checks the optional body `{"version": …}`, then `no_channel`, then refuses `409 busy` (state not `idle`, which includes `installed`), `409 no_update` (nothing offered) and `409 version_mismatch` (the named version is not the offer). `start_job()` sets the state before answering `202 {}`, so the next `GET /update` already shows the job. `check_handler()` refuses any body with `unexpected_body`, then goes through the same `start_job()`.

`install()` on the worker, which calls it between `slate_display_flash_write_begin()` and `slate_display_flash_write_end()`, as the upload does:

1. Takes the offer, sets `downloading`, picks the inactive slot (`no_ota_partition`), allocates a `CHUNK_BYTES` buffer and an HTTP client (`out_of_memory`).
2. `open_with_redirects()` on the offer's `url`, with 404/410 meaning `release_gone`. A missing or non-positive `Content-Length` is `download_failed`; one larger than the slot is `too_large`. `total` is published for progress.
3. Reads the 288-byte prefix and refuses, before anything is erased: `not_an_image` (`slate_ota_image_prefix()`), `version_mismatch` (the image's `esp_app_desc_t.version` is not the manifest's `version`).
4. `esp_ota_begin(slot, total, …)`, then reads in windows of `READ_BYTES` (1024), feeding each chunk to `mbedtls_sha256_update()` and `esp_ota_write()` and publishing `received`. The `DOWNLOAD_BUDGET_US` (600 s) budget is checked between reads; expiry, a short read or EOF is `download_failed`.
5. Compares the hex SHA-256 of the stream with the manifest's, case-insensitively (`checksum_mismatch`). A failure after `esp_ota_begin()` succeeded (a write, the budget, a short read, the checksum) calls `esp_ota_abort()`, leaving the slot blank. A failure of `esp_ota_begin()` itself, or of step 6, does not call it: `esp_ota_end()` consumes the handle whether or not it succeeds.
6. `esp_ota_end()` and `esp_ota_set_boot_partition()`, mapped by `ota_error_code()` exactly as `refuse_ota_error()` maps them for the upload.
7. On success: state `installed`, the offer cleared, and `schedule_reboot()` arms a 3000 ms timer (`REBOOT_DELAY_MS`), long enough for one `GET /update` poll to see `installed`. The new image boots pending verification and goes through the boot health check above.

`install()` returns true only for `release_gone`; the worker then posts itself `JOB_CHECK`, which runs whether or not the schedule is on, so the current release replaces the stale offer. The download is not `esp_https_ota()` because that API moves the boot partition before the stream's hash could be compared ([DESIGN.md §11.4](../DESIGN.md#114-release-ota)).

### The schedule setting

`settings_handler()` takes `{"scheduled": true|false}`, writes it as `u32` under the NVS key `SLATE_KEY_UPDATE_SCHED` (`"upd_sched"`, `slate_store`), updates `s_update.scheduled` and posts `JOB_RESCHEDULE`. It answers `204`. `load_scheduled()` treats an absent key as on, and a read error as on with a warning. A factory reset erases NVS, so it returns to on. The setting only gates the schedule: `next_check_us` keeps running while it is off, so switching it back on checks at once if the due time has passed.

### Publishing: the flashing page and the channel

`tools/flasher/build.sh <version> [build-dir] [out-dir]` refuses a version starting with `v`, runs `npm ci` in `flasher/` (ESP Web Tools, pinned in `flasher/package.json`), copies `flasher/index.html` and the whole `esp-web-tools/dist/web` tree with its licence into `out-dir`, then runs the two manifest scripts. The result refers to no other origin.

`tools/flasher/manifest.py` reads `flash_project_args` from the build directory (the offsets `idf.py flash` uses), checks the offsets of `slate.bin` and `ota_data_initial.bin` against `ota_0` and `otadata` in `firmware/partitions.csv`, checks `partition-table.bin` against `CONFIG_PARTITION_TABLE_OFFSET` in the build's `sdkconfig`, checks the header of `slate.bin` (`0xE9`, chip id `0x09`), refuses two images with one file name, copies the images to `firmware/<version>/`, and writes `manifest.json`.

`tools/ota/manifest.py` hashes `firmware/<version>/slate.bin` in the assembled directory, reads the version out of that image's app descriptor (offset `0x30`, 32 bytes), reads `board` from `SLATE_API_MODEL_ID` in `slate_api.h` and `min_schema` from `SLATE_CONFIG_SCHEMA_MIN` in `slate_config.h`, and writes `ota/manifest.json` with `url` = base URL + `firmware/<version>/slate.bin`. The base URL is `SLATE_CHANNEL_BASE_URL`; it must be `https://`.

`flasher/index.html` is static: `<esp-web-install-button manifest="manifest.json">` does the flashing, and a module script fetches `manifest.json` to fill in the version and the release-notes link (`…/releases/tag/v<version>`), or shows `unknown`.

The release workflow (`.github/workflows/release.yml`) runs `tools/flasher/build.sh` with the tag's version and `SLATE_CHANNEL_BASE_URL=https://<owner>.github.io/<repo>/`, and deploys the directory to GitHub Pages, which therefore carries one release at a time. That is why an offer cached before a new tag can answer `release_gone`.

### The editor

`UpdatePanel` (`editor/src/ui/UpdatePanel.tsx`) is mounted in the sidebar of `editor/src/App.tsx` with four callbacks over `DeviceClient` (`editor/src/lib/api.ts`): `update()`, `checkForUpdate()`, `installUpdate(version)` (always sends the version it displayed) and `setUpdateSchedule(scheduled)`. Its state machine:

- **Not rendered** until the first `GET /update` succeeds.
- **Polling**: one fetch on mount, then every `BUSY_POLL_MS` (1500 ms) while `state` is `checking` or `downloading`, otherwise every `IDLE_POLL_MS` (60 000 ms). Only `tick()` picks the interval. `run()`, behind **Check now**, **Install** and the checkbox, fetches once after the request and does not reschedule, so the timer armed by the last `tick()` (60 000 ms on an idle panel) stays: progress can sit at 0% and `Checking…` can stay for up to 60 s, and a download that ends inside that wait reboots the panel without the section having shown `installed`. A failed fetch keeps the last answer, so `installed` stays on screen across the reboot until the panel answers again.
- **No channel** (`manifest_url === null`): one note, no controls.
- **Frozen**: buttons and checkbox are disabled while `state` is `checking`, `downloading` or `installed`, or while a POST of its own is pending.
- **Actions**: `run()` posts, then refreshes. Install first asks `window.confirm()`. A failed POST becomes the `failure` line: `ApiError` with `status === 0` is `The panel did not answer.` (the client's own `unreachable`, kept apart from the panel's `unreachable` about the channel); an `ApiError` with a code is `updateError(code)`; anything else, including the code `unknown` and a missing session, is `The panel did not accept that request.`

`editor/src/lib/update.ts` holds the wording: `UPDATE_MESSAGES` (one sentence per code), `updateError()` (falls back to `The last update job failed: <code>.`), `updateHeadline()` (per `state`, and for `idle` whether `available` is set), `updatePercent()` (0 when `progress` is null or `total <= 0`, clamped to 0–100), `checkedAgo()` (`just now` under 90 s, minutes under 5400 s, hours under 172 800 s, then days) and `updateNote()` (follows `scheduled`; both variants say the panel installs nothing on its own). The `error` field of `GET /update` is shown through `updateError()` as a warning.

Invariants: [10](../invariants.md) (nothing installs itself, and the note says so with the schedule on or off) and [11](../invariants.md) (every failure code `slate_update.c` can report has a sentence, and an unknown code is shown).

## Schema

The device API payloads (`GET /update`, the upload's answer, every error code) are specified in [API.md](../API.md#firmware-updates). The two files this feature publishes:

**`ota/manifest.json`**, the release manifest the panel fetches:

| Field | Type | Written from | Panel's check |
|---|---|---|---|
| `version` | string | the image's `esp_app_desc_t.version` | parses as `MAJOR.MINOR.PATCH[-suffix]`, fits 31 characters, newer than the running version; must equal the downloaded image's version |
| `board` | string | `SLATE_API_MODEL_ID` (`waveshare-s3-touch-7`) | equals `SLATE_API_MODEL_ID` |
| `url` | string | base URL + `firmware/<version>/slate.bin` | `https://`, under 256 characters |
| `sha256` | string | SHA-256 of that file, lowercase hex | 64 hex digits; equals the stream's hash, any case |
| `min_schema` | number | `SLATE_CONFIG_SCHEMA_MIN` | at least 1 and at most `SLATE_CONFIG_SCHEMA_MAX` |

The whole document must be at most 2048 bytes. Unknown fields are ignored. There is no signature: TLS with the certificate bundle authenticates the channel and the hash authenticates the image ([DESIGN.md §11.4](../DESIGN.md#114-release-ota)).

**`manifest.json`**, the ESP Web Tools manifest: `name` `"Slate"`, `version`, `new_install_prompt_erase: true` (erase is offered, not forced), `new_install_improv_wait_time: 0` (Slate provisions WiFi over its setup access point, not Improv serial), and one build for `chipFamily` `ESP32-S3` whose `parts` are every image in `flash_project_args` as `{"path": "firmware/<version>/<file>", "offset": <int>}`: bootloader, partition table, `ota_data_initial.bin` and `slate.bin`.

## Interfaces

Routes: `POST /api/v1/ota/upload`, `GET /api/v1/update`, `POST /api/v1/update/check`, `POST /api/v1/update/install`, `POST /api/v1/update/settings`, all requiring the device token; see [API.md](../API.md#post-otaupload).

Firmware functions:

- `slate_ota_init(void)` (`slate_ota.h`): registers the upload route. Call after `slate_api_init()`.
- `slate_ota_start_boot_health(void)`: starts the health task when the running image is pending verification; `ESP_OK` without a task otherwise.
- `slate_ota_image_prefix(const void *prefix, size_t len)`: the shared header check; returns the image's `esp_app_desc_t` or NULL. Used by both OTA paths.
- `SLATE_OTA_IMAGE_PREFIX_BYTES`: how many bytes the check needs.
- `slate_update_init(void)` (`slate_update.h`): registers the four routes and starts the worker. Call after `slate_api_init()` and `slate_store_init()`. `ESP_ERR_INVALID_STATE` on a second call, `ESP_ERR_NO_MEM` without a mutex or task.

Command-line tools:

| Command | Arguments and environment |
|---|---|
| `tools/ota/upload.sh <host> [image]` | `SLATE_TOKEN` required. `host`: address, name or `http(s)://` URL. `image` default `firmware/build/slate.bin`. Exit 0 when the panel reports the uploaded version (or merely answers, if the upload's answer carried no version); a warning says when the old and new versions are the same string, 1 on failure, 2 on usage. |
| `tools/flasher/build.sh <version> [build-dir] [out-dir]` | defaults `firmware/build`, `flasher/dist`; `SLATE_CHANNEL_BASE_URL`. Needs `node` and network on the first run. |
| `tools/flasher/manifest.py --build-dir D --version V --out O [--repo R]` | called by `build.sh`. |
| `tools/ota/manifest.py --dist D --version V --base-url U [--repo R]` | called by `build.sh`. |

Editor: `UpdatePanel` props `onFetch`, `onCheck`, `onInstall(version)`, `onSchedule(scheduled)`; the exports of `editor/src/lib/update.ts` listed under Data flow.

## Configuration

| Name | Kind | Default | Read by |
|---|---|---|---|
| `SLATE_UPDATE_MANIFEST_URL` | CMake definition: `idf.py -DSLATE_UPDATE_MANIFEST_URL='"https://…"' build`; `'""'` builds without a channel | `https://mateuszsikora.github.io/slate/ota/manifest.json` | `slate_update.c` |
| `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE` | Kconfig, `firmware/sdkconfig.defaults` | `y` | bootloader, `esp_ota_*`, `slate_ota.c` |
| `upd_sched` (`SLATE_KEY_UPDATE_SCHED`) | NVS `u32`, set by `POST /update/settings` | absent = on | `slate_update.c` |
| `SLATE_TOKEN` | environment | none, required | `tools/ota/upload.sh` |
| `SLATE_CHANNEL_BASE_URL` | environment | `https://mateuszsikora.github.io/slate/` | `tools/flasher/build.sh` |
| `PROJECT_VER` | CMake variable; the release workflow passes the tag's version | `git describe` | ESP-IDF, into `esp_app_desc_t.version` |

Fixed constants, not configurable: upload stall 30 s and budget 300 s, upload reboot delay 500 ms, health deadline 60 s from boot with 1 s attempts every 250 ms, first check 60 s after start, check period 24 h, retry 1 h, offline retry 5 min, HTTP read timeout 15 s, download budget 600 s, install reboot delay 3 s, at most 3 redirects. `SLATE_OTA_SELFTEST`, `SLATE_UPDATE_SELFTEST` and `SLATE_OTA_ROLLBACK_SELFTEST` are test build flags (see Tests).

## Failure modes

### API codes

The upload answers `400 empty_body`, `413 too_large`, `400 truncated`, `400 not_an_image`, `400 invalid_image`, `409 pending_verify`, `500 no_ota_partition`, `500 ota_failed` or `500 out_of_memory`, plus `401 unauthorized` from `slate_api`. Before `esp_ota_begin()` (nothing touched): `empty_body`, `too_large`, `no_ota_partition`, `out_of_memory`, `not_an_image`, `pending_verify`, and a `truncated` inside the first 288 bytes. After it (target slot blank): a later `truncated`, `invalid_image`, and `ota_failed` or `out_of_memory` from `esp_ota_write()`, `esp_ota_end()` or `esp_ota_set_boot_partition()`.

`POST /update/install` and `POST /update/settings` read their small bodies through `slate_api_recv_body()`, so `truncated` there also means the body had not all arrived 5 s after reading started ([its time limit](../API.md#refusing-a-request-that-has-a-body)). The upload keeps its own two deadlines above. The update routes' refusals and the codes reported in `GET /update`'s `error` are listed in [API.md](../API.md#firmware-updates); each has its editor sentence in `UPDATE_MESSAGES`, quoted in [updates-user.md](updates-user.md#messages-in-the-firmware-updates-section). Causes by code, beyond Data flow above: `unreachable` is a connection failure, an HTTP status other than 200, 404, 410 or a redirect, a failed redirect, more than three redirects, or an empty manifest body; `download_failed` is a missing `Content-Length`, a read error, EOF before `total`, or the 600 s budget; `out_of_memory` from a job is a failed client or buffer allocation.

### Editor text

Every sentence in `editor/src/lib/update.ts` and `UpdatePanel.tsx` is quoted with its cause in [updates-user.md](updates-user.md#messages-in-the-firmware-updates-section). A code the editor does not know reaches the user as `The last update job failed: <code>.` (invariant 11).

### Script messages

`tools/ota/upload.sh`: its messages are quoted in [updates-user.md](updates-user.md#install-a-build-over-wifi-with-toolsotauploadsh).

`tools/flasher/manifest.py`, prefixed `flasher: `: ``no <dir>/flash_project_args — run `idf.py -B <name> build` first``, `<file> names <image>, which does not exist`, `<file> names no images`, `firmware/partitions.csv has no <partition> partition`, `<image> would be written at <offset>, but partitions.csv puts <partition> at <offset> — this build was configured against a different table`, `partition-table.bin would be written at <offset>, but this build's CONFIG_PARTITION_TABLE_OFFSET is <offset>`, `<image> is too short to be an application image`, `<image> is not an ESP application image (no 0xE9 magic)`, `<image> is not an ESP32-S3 image (chip id <id>) — wrong board?`, `two images share a file name and would overwrite each other`.

`tools/ota/manifest.py`, prefixed `ota manifest: `: `version should not carry the tag's leading v: <version>`, `the channel must be https, not <url>`, `no <dist>/firmware/<version>/slate.bin — run tools/flasher/build.sh first`, `<image> is too short to be an application image`, `<image> is not an ESP32-S3 application image`, `no <macro> in <header>`. It warns without failing with `  note: the images are published under <dir>, and the image itself reports <version>` and `  note: <version> is not MAJOR.MINOR.PATCH — a panel will not offer it`.

`tools/flasher/build.sh`: `version should not carry the tag's leading v: <version>, not v<version>`, exit 2 with its usage on wrong arguments.

### Log lines

Tags `ota` (`slate_ota`), `update` (`slate_update`) and `slate` (`main.c`). Grouped by cause:

- **A pending image is being judged.** `W ota: <slot> is pending verification; GET /info must answer within 60 s`, then either `I ota: boot health passed on <ifkey> at <ip> after <ms> ms — <slot> is valid` or `E ota: boot health deadline expired — rolling back`. Also `E ota: marking the healthy image valid: <err>` (retried until the deadline), `E ota: marking the image invalid failed: <err> — restarting pending image`, `E ota: no memory for the boot health task` (rolls back), `E ota: reading OTA state for <slot>: <err>` and `E slate: OTA boot health unavailable: <err>` (no health check this boot).
- **An upload was refused.** `W ota: upload with no body`, `W ota: upload of <n> B does not fit <slot> (<size> B)`, `W ota: upload stopped after <n> of <total> B` (before erasing) or `… B, <slot> is now blank` (after), `W ota: body is not an esp32s3 application image`, `E ota: no second application partition to write to`, `E ota: <esp_ota call>: <err>`.
- **An upload succeeded.** `I ota: receiving "<new>" (<n> B) into <slot>, over the running "<old>"`, `I ota: <slot> written, booting it in 500 ms`, `W ota: rebooting into the uploaded image`; `E ota: no reboot timer — restarting now, the response may be lost`.
- **The channel is missing.** `E update: the manifest URL is not https; this panel has no update channel`, `E update: no memory for the update task; no checks will be made`, `E slate: release updates unavailable: <err> — continuing`, `E slate: development OTA unavailable: <err> — continuing`.
- **A check or install failed.** Every failure logs `W update: update job failed: <code>`, preceded where there is more to say by one of: `W update: connecting: <err>`, `W update: server answered <status>`, `W update: the channel answered <status>: it does not publish this`, `W update: redirected off TLS`, `W update: more than 3 redirections`, `W update: manifest announces <n> B`, `W update: manifest is for board "<board>", this panel is a waveshare-s3-touch-7`, `W update: release <v> needs configuration schema <n>; this panel supports <n>`, `W update: image served without a Content-Length`, `W update: image of <n> B does not fit <slot> (<size> B)`, `W update: the served body is not an esp32s3 application image`, `W update: manifest promises <v>, the image says <v>`, `W update: download budget expired inside the first 288 B`, `W update: download budget expired after <n> of <total> B`, `W update: download stopped after <n> of <total> B`, `E update: checksum mismatch: the manifest names <16 hex>…, the download is <16 hex>…`, `E update: <esp_ota call>: <err>`, and after any failure past `esp_ota_begin()`, `W update: <slot> is now blank`.
- **The schedule.** `W update: reading the update schedule: <err>; checking daily`. Informational lines confirm the rest: `release channel ready: <url> (daily check on|off)`, `next check in <s> s`, `the daily check is off; nothing is scheduled`, `the daily check is now on|off`, `release <v> is available over the running <v>`, `<v> is current; the channel offers <v>`.
- **An install succeeded.** `I update: installing <v> into <slot>`, `I update: <v> installed into <slot>, rebooting in 3000 ms`, `W update: rebooting into the installed release`; `E update: no reboot timer — restarting now`.

## Tests

- `editor/tests/update.test.ts` covers `editor/src/lib/update.ts`: the headline for an offer and for a current panel; `updatePercent()` bounds and a zero `total`; `checkedAgo()` granularity; `updateNote()` following the schedule and the never-checked case; invariant 10 (`both notes keep the promise that nothing installs itself`); invariant 11 (`every failure the update component can report has a sentence` scans `slate_update.c` for codes in five source shapes, fails if any shape matches nothing, and requires a sentence for each; `an unrecognised code is shown rather than swallowed`). Run with `npm test` in `editor/`, in CI's `editor` job ([testing.md](../guides/testing.md#editor-tests)).
- **`SLATE_OTA_SELFTEST`** (`slate_ota_selftest()` at the end of `slate_ota.c`, run from `main.c` after `slate_ota_init()`): `chunk_want()` never asks past the end of the body; `slate_ota_image_prefix()` recognises the first bytes of the running partition and returns its version, and refuses them one byte short, with the image magic altered, with the chip id set to `ESP_CHIP_ID_ESP32`, and with the app description's magic word altered. It reads flash and writes nothing.
- **`SLATE_UPDATE_SELFTEST`** (`slate_update_selftest()` at the end of `slate_update.c`, run from `main.c` after `slate_update_init()`): `parse_version()` on a release, a prerelease and seven shapes it refuses (`1.2`, `1.2.0.4`, `1.2.0rc1`, `v1.2.0`, `1..0`, empty, `NULL`); `is_newer()` comparing by number (`1.10.0` over `1.9.9`), a release over its prerelease and never the reverse, two prereleases unordered, and a development build offered any release; `read_window()`; and `parse_manifest()` accepting a complete manifest and refusing another board (`board_mismatch`), `min_schema` above `SLATE_CONFIG_SCHEMA_MAX` (`schema_too_new`), an `http://` URL (`insecure_url`), a checksum of 63 characters or with a non-hex digit, version `1.2`, `min_schema` 0, a version too long for `esp_app_desc_t`, a missing field and an HTML page (all `manifest_invalid`). It calls the parsers only, not the routes or the worker.
- `SLATE_OTA_ROLLBACK_SELFTEST` (`firmware/main/main.c`, `ota_rollback_selftest()`) is a negative control with no `CHECK`: uploaded over development OTA, the image calls `abort()` before the API and network start, but only while it is pending verification, so the panel must return to the previous slot unattended. `SLATE_COREDUMP_SELFTEST` exercises the same rollback after a crash at the end of startup. CI compiles all four, `SLATE_OTA_SELFTEST`, `SLATE_UPDATE_SELFTEST`, `SLATE_OTA_ROLLBACK_SELFTEST` and `SLATE_COREDUMP_SELFTEST`, in its self-test build and runs none of them ([testing.md](../guides/testing.md#firmware-self-tests)); [m1-exit-test.md](../m1-exit-test.md) records the rollback passing on hardware.
- CI's `flasher` job runs `tools/flasher/build.sh 0.0.0-ci firmware/build-release` on the release image, so both manifest scripts and their offset and header checks run on every pull request; it reports both manifests in the job summary ([development.md](../guides/development.md#ci)).
- Not covered by any automated test: the upload handler beyond the image check, the boot health check, the routes, fetching the manifest, redirects, the streamed SHA-256, the scheduler's timing, the `UpdatePanel` component itself, `tools/ota/upload.sh`, and `flasher/index.html`. They are verified on a panel.

## See also

- [updates-user.md](updates-user.md)
- [API.md: `POST /ota/upload`](../API.md#post-otaupload) and [Firmware updates](../API.md#firmware-updates)
- [DESIGN.md §11](../DESIGN.md#11-ota-and-untethered-development) and [§6.3](../DESIGN.md#63-partition-table)
- [development.md: Releases](../guides/development.md#releases) and [Putting a build on a panel](../guides/development.md#putting-a-build-on-a-panel)
- [invariants.md](../invariants.md), rules 10 and 11
- [diagnostics-technical.md](diagnostics-technical.md): the core dump a rolled-back crash leaves behind
- [panel-technical.md](panel-technical.md): `app_main`'s start-up order
