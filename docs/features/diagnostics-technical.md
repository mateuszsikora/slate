# Diagnostics: technical

A panic writes an ELF core dump into the `coredump` flash partition. `firmware/components/slate_coredump` reports at every boot what that partition holds and serves it as `GET /api/v1/coredump`; `tools/coredump/fetch.sh` downloads it and symbolicates it with `esp-coredump`. The reasoning is in [DESIGN.md §11.3](../DESIGN.md#113-logs-and-crashes-without-a-cable), the endpoint's contract in [API.md](../API.md#get-coredump), the partition's size in [DESIGN.md §6.3](../DESIGN.md#63-partition-table), and what a dump may contain in [DESIGN.md §12](../DESIGN.md#12-security). The log stream and `reset_reason` in `GET /status`, the other two parts of §11.3, belong to [API.md](../API.md#get-status).

## Data flow

### Writing

Nothing in Slate writes the partition. ESP-IDF's panic handler writes the dump (`CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH`, ELF format) at the base of the partition labelled `coredump` (`firmware/partitions.csv`: data/coredump, offset `0xFE0000`, size `0x20000`), overwriting whatever was there, and the chip resets with `ESP_RST_PANIC`. If the image that crashed was pending verification, the bootloader rolls back to the other slot ([updates-technical.md](updates-technical.md)), so the running firmware is often not the one that wrote the dump. The partition is outside both application slots, NVS and LittleFS, so an OTA, a rollback and a factory reset (`slate_store` erases NVS and LittleFS) leave it alone. No endpoint erases it.

### Resolving the partition state

`dump_status()` answers "is there a dump, is it intact, how big is it" and caches the answer in `s_dump`, because only the panic handler writes the partition and it does not return:

1. `esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_COREDUMP, NULL)`; no partition gives `ESP_ERR_INVALID_STATE`.
2. It reads the first word, the dump's length field. `0xFFFFFFFF` (`BLANK_LENGTH`, erased flash) gives `ESP_ERR_NOT_FOUND`. This step exists because `esp_core_dump_image_check()` in ESP-IDF v5.5 returns `ESP_ERR_INVALID_SIZE`, not `ESP_ERR_NOT_FOUND`, for a blank partition.
3. `esp_core_dump_image_check()` verifies the checksum over the whole dump (`ESP_ERR_INVALID_SIZE` or `ESP_ERR_INVALID_CRC` when it fails), then `esp_core_dump_image_get()` returns its size.

`ESP_OK`, `ESP_ERR_NOT_FOUND`, `ESP_ERR_INVALID_SIZE`, `ESP_ERR_INVALID_CRC` and `ESP_ERR_INVALID_STATE` are cached for the rest of the uptime. Any other error, a failed flash read, is not cached and is asked again on the next call. The check costs hundreds of flash transactions with the cache off, which is why ESP-IDF's own boot-time check is disabled (`CONFIG_ESP_COREDUMP_CHECK_BOOT=n`) and this one runs once.

### The boot report

`app_main()` in `firmware/main/main.c` calls `slate_coredump_report()` in the boot report, after the storage lines and independent of the HTTP server, so a boot whose server did not start still describes its crash. Log capture (`slate_ws_capture_init()`) is installed before it, so the line also reaches the WebSocket log backlog. The report:

- logs `no core dump on flash` for `ESP_ERR_NOT_FOUND`;
- logs the unreadable line for any other non-`ESP_OK` status;
- otherwise calls `esp_core_dump_get_summary()` into a zeroed heap buffer, formats the crashed task (`exc_task`, quoted, or `unknown`), the program counter (`exc_pc`) and the image (`app_elf_sha256`, compared with `esp_app_get_elf_sha256_str()` over `APP_ELF_SHA256_SZ - 1` characters, which is `CONFIG_APP_RETRIEVE_LEN_ELF_SHA`, ESP-IDF's default of 9 since Slate does not set it), and logs them as a warning. The summary fields are tested for emptiness because the call succeeds even when it found nothing to fill them with, as after a stack overflow.

### Serving

`start_api()` in `main.c` calls `slate_coredump_init()` after `slate_api_init()`. It registers `GET /api/v1/coredump` (`SLATE_API_BASE_PATH "/coredump"`) through `slate_api_register_uri()` with `SLATE_API_AUTH_DEVICE_TOKEN`: a valid bearer credential on every interface, the setup access point included. `coredump_handler()` runs on the HTTP server's task:

1. `dump_status()`; anything but `ESP_OK` goes to `refuse_dump_status()`, which maps it to an error document (below).
2. A `CHUNK_BYTES` (4096 B) buffer from PSRAM (`heap_caps_malloc(…, MALLOC_CAP_SPIRAM)`), falling back to `malloc()`; neither gives `500 out_of_memory`.
3. A loop reads the partition with `esp_partition_read()` and sends each chunk with `httpd_resp_send_chunk()`. The content type `application/octet-stream` and `Content-Disposition: attachment; filename="coredump.bin"` are set just before the first chunk, because `esp_http_server` holds the status line until then: a read that fails before anything was sent is still answered with an error document.
4. The loop stops on a read failure, on a send failure (the socket's send timeout, a client that stopped reading), or when `SEND_BUDGET_US` (300 s) has passed with bytes left, so a slow link cannot hold the one HTTP task past the OTA health deadline. After the first chunk a stop returns `ESP_FAIL` without the terminating chunk, so the client sees a broken transfer, never a short dump. A complete body ends with `httpd_resp_send_chunk(req, NULL, 0)`.

What is not bounded: a client that accepts a few bytes inside every send window keeps resetting the socket timeout, and `httpd_resp_send_chunk()` does not return until its chunk is out.

The body is the partition's bytes as the panic handler wrote them, which is what `esp-coredump --core-format raw` and `idf.py coredump-info` read; see Schema.

### Fetching

`tools/coredump/fetch.sh`:

1. checks its arguments (one to three) and `SLATE_TOKEN`; prefixes `http://` to a host without a scheme;
2. creates the output directory and a temporary file `<output>.XXXXXX` beside the output, removed on exit;
3. runs `curl --config -` with the `Authorization: Bearer` header written to its standard input, so the token is not in the process list, with `--connect-timeout 5 --max-time 310`, writing the body to the temporary file and capturing the status code;
4. on `200` moves the temporary file onto the output, so a `404` or an error never truncates an earlier download, and prints its size; on any other status prints the `error` field, read from the body by `json_field()` with `python3`;
5. stops on `-` as the ELF, on a missing ELF, or when `esp-coredump` is not on `PATH`, printing the command to run instead; otherwise `exec`s `esp-coredump info_corefile --core <output> --core-format raw <elf>`.

Its `--max-time 310` is the device's 300 s budget plus a margin for the last chunk, so a download the device would finish is never cut off by the script. One that outlasts the budget still ends as a broken transfer (`curl exit 18`), because the device abandons it without a terminating chunk.

## Schema

The response body is ESP-IDF's flash core dump, unchanged: its 24-byte header (the first word is the total length), an ELF core file, and a trailing CRC32 checksum. The ELF holds each task's control block, registers and used stack, and the notes `esp_core_dump_get_summary()` reads, among them the crashed task and the crashing image's ELF SHA-256 string. `CONFIG_ESP_COREDUMP_CAPTURE_DRAM` is off, so `.bss`, `.data` and the heap are not in it. #14 measured 21 988 B to 26 020 B against the 128 KB partition; see [DESIGN.md §6.3](../DESIGN.md#63-partition-table).

## Interfaces

`firmware/components/slate_coredump/include/slate_coredump.h`:

| Function | Called from | Contract |
|---|---|---|
| `esp_err_t slate_coredump_init(void)` | `start_api()` in `main.c`, after `slate_api_init()` | Registers the route; returns what `slate_api_register_uri()` returned. A failure degrades the panel, it does not stop the boot. |
| `void slate_coredump_report(void)` | `app_main()`, in the boot report | Logs one line about the partition. Needs no network or HTTP server. |
| `bool slate_coredump_partition_is_blank(void)` | `coredump_selftest()` in `main.c`, only with `SLATE_COREDUMP_SELFTEST` | True only for an erased partition; a corrupt dump is not blank. |

The route: `GET /api/v1/coredump`, bearer credential required, `200 application/octet-stream` with the body above, or an error document as listed in Failure modes.

`tools/coredump/fetch.sh <host> [elf] [output]`:

| Argument or variable | Default | Meaning |
|---|---|---|
| `host` | required | address, mDNS name or URL; `http://` is added when no scheme is given |
| `elf` | `firmware/build/slate.elf` | the `.elf` of the image that crashed; `-` downloads only |
| `output` | `firmware/build/coredump.bin` | where the dump is written |
| `SLATE_TOKEN` | required | the bearer credential ([API.md](../API.md#base-and-authentication)) |

It needs `bash`, `curl` and `python3`, and `esp-coredump` from ESP-IDF's environment for the symbolication step. Exit status: `2` for a wrong argument count (usage on standard error); `1` for an unset `SLATE_TOKEN`, a curl failure, any status other than `200`, a missing ELF or a missing `esp-coredump`; `0` after a download with `-`; otherwise the exit status of `esp-coredump`.

## Configuration

Set in `firmware/sdkconfig.defaults`, read by ESP-IDF's `espcoredump` component:

| Option | Value | Why |
|---|---|---|
| `CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH` | `y` | a panic writes the dump to the `coredump` partition |
| `CONFIG_ESP_COREDUMP_DATA_FORMAT_ELF` | `y` | the format `esp-coredump` symbolicates and the summary reads |
| `CONFIG_ESP_COREDUMP_CHECK_BOOT` | `n` | `dump_status()` does the check once instead |
| `CONFIG_ESP_COREDUMP_CAPTURE_DRAM` | `n` (ESP-IDF default) | keeps globals and the heap out of the dump, and the dump inside 128 KB. Stacks are still in it, and a handler that checks a request holds a copy of the token on its stack (`slate_store_device_token_copy()` in `slate_api.c`, `slate_ws.c`), so a dump taken during one carries the token; that is why the route needs the token ([`slate_coredump_init()`](../../firmware/components/slate_coredump/slate_coredump.c)) |
| `CONFIG_ESP_COREDUMP_CHECKSUM_CRC32` | ESP-IDF default | needs less stack inside the panic handler than SHA-256 |

`slate_coredump.c` stops the build with `#error "slate_coredump needs CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH and CONFIG_ESP_COREDUMP_DATA_FORMAT_ELF"` when either of the first two is off. It fires in practice on a working tree whose `firmware/sdkconfig` predates those lines, since ESP-IDF reads `sdkconfig.defaults` only when no `sdkconfig` exists: delete `firmware/sdkconfig` and reconfigure.

Compile-time constants in `slate_coredump.c`: `CHUNK_BYTES` (4096), `SEND_BUDGET_US` (300 s), `BLANK_LENGTH` (`0xFFFFFFFF`). Build flag: `-DSLATE_COREDUMP_SELFTEST=1`, passed both to this component and to `main` (see Tests).

## Failure modes

Errors the route returns, as `{"error": "<code>"}`:

| Status and code | Cause |
|---|---|
| `401 unauthorized` | no valid bearer credential (`slate_api`) |
| `404 no_coredump` | the partition is blank: nothing has crashed since it was last erased |
| `500 corrupt_coredump` | `ESP_ERR_INVALID_SIZE` or `ESP_ERR_INVALID_CRC`: data in the partition whose length or checksum is wrong, such as a dump whose write failed or bytes left from an older flash layout |
| `500 coredump_read_failed` | no `coredump` partition in the table (`ESP_ERR_INVALID_STATE`), or a flash read failed before the first chunk |
| `500 out_of_memory` | no 4 KB buffer in PSRAM or internal memory |
| broken chunked transfer, no error document | a read or send failed, or the 300 s budget ran out, after the first chunk |

Log lines, tag `coredump`:

**A dump is waiting.** `core dump on flash: <n> B, task "<task>" at pc 0x<pc>, image <sha> (this firmware|NOT this firmware) — GET /api/v1/coredump` (WARN), with `unknown` for a task or image the dump did not record; or `core dump on flash: <n> B, no summary available — fetch it from GET /api/v1/coredump` (WARN) when the summary could not be allocated or read. `NOT this firmware` means the build's `.elf` cannot symbolicate it.

**The dump or the partition cannot be trusted.** `core dump on flash is unreadable (<error>) — GET /api/v1/coredump says so too` (ERROR) at boot; `core dump on flash is corrupt: <error>` (ERROR) on a request answered `corrupt_coredump`.

**Flash or the partition table.** `no coredump partition in the table` (ERROR): the flash layout has no `coredump` partition and no dump can ever be written. `reading the core dump partition: <error>` (ERROR) on a request answered `coredump_read_failed`. `core dump read at 0x<offset>: <error>` (ERROR): a read failed mid-transfer.

**The transfer stopped.** `client stopped reading after <n> of <m> B` (WARN), `abandoning the response after <n> of <m> B — 300 s budget spent` (WARN).

**The route is missing.** `core dump retrieval unavailable: <error> — continuing` (ERROR, tag `slate`): `slate_coredump_init()` failed; the boot report still runs.

`sending <n> B of core dump from coredump` (INFO) marks the start of a transfer.

`fetch.sh`'s messages, on standard error unless noted: `wrote <output> (<n> bytes)` (standard output); `no core dump on <base> — nothing has panicked since the partition was last erased` for a `404`; `core dump refused: HTTP <status> <error code>` for any other status; `could not fetch from <base>: curl exit <n>` for a connection failure, timeout (`28`) or broken transfer (`18`); `no ELF at <path> — the dump is downloaded; symbolicate it with:` and ``esp-coredump is not on PATH — run `. $IDF_PATH/export.sh` first. The dump is downloaded and the command is:``, each followed by the `esp-coredump` command line; `symbolicating against <elf name>` (standard output) before `esp-coredump` runs; and bash's `SLATE_TOKEN: set SLATE_TOKEN to the device token (DESIGN.md §4.3)` for an unset token.

## Tests

- **Firmware self-test** `SLATE_COREDUMP_SELFTEST` is a forced crash, not a set of `CHECK`s. It compiles `slate_coredump_partition_is_blank()` and `coredump_selftest()` in `main.c`, which `app_main()` calls at the end of startup, before `slate_ota_start_boot_health()`. It calls `abort()` only when the reset reason is not `ESP_RST_PANIC` and the partition is blank, so it fires once: installed by OTA, the image panics while pending verification, the bootloader rolls back, and the previous image serves the dump. It logs `coredump selftest: panicking to write a core dump` (ERROR) before the panic, and `coredump selftest: this boot follows a panic; not panicking again` or `coredump selftest: the partition is not blank; not panicking again` (WARN) when a guard holds. Erasing the partition (`esptool.py -p <port> erase_region 0xFE0000 0x20000`) arms it again. How to build and install a self-test is in [Firmware self-tests](../guides/testing.md#firmware-self-tests).
- **CI** compiles it in the `Compile hardware self-tests` step of `.github/workflows/ci.yml`, so its guards keep compiling. It does not run it.
- **Host tests**: none. There is no test for `tools/coredump/fetch.sh`.
- **Not covered** by any automated test: the status mapping in `dump_status()` and `refuse_dump_status()`, the streaming loop and its budget, the boot report's formatting and image comparison, and `fetch.sh`'s handling of statuses and the earlier output file.
- No invariant in [invariants.md](../invariants.md) covers this feature.

## See also

- [diagnostics-user.md](diagnostics-user.md): downloading and reading a dump.
- [API.md, `GET /coredump`](../API.md#get-coredump): the endpoint's contract.
- [DESIGN.md §11.3](../DESIGN.md#113-logs-and-crashes-without-a-cable): why core dumps leave the panel over the network.
- [updates-technical.md](updates-technical.md): OTA and the rollback that makes the dump outlive the image that wrote it.
- [S-3's record](../spikes/s3.md): the panic handler reporting success after a failed dump write, the reason `corrupt_coredump` is its own answer.
