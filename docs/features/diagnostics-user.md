# Diagnostics: core dumps

When the firmware crashes, the panel restarts and keeps a record of the crash, a core dump, in its flash. The dump says which task crashed and where, and with the firmware's `.elf` file it turns into a backtrace through the source code: the thing a bug report about a crash needs. You download it over the network with `tools/coredump/fetch.sh`; no cable is needed.

## Tell whether the panel has crashed

- In the editor's device panel, **Last reset** reads `panic, boot #<n>` after a crash. Any other reason, such as `power_on`, is not a crash.
- Every start, the panel logs one line about its dump, tagged `coredump`. The editor's **Log** panel shows it while it is still in the panel's retained log:
  - `no core dump on flash`: the panel has not crashed since its flash was last erased.
  - `core dump on flash: 24576 B, task "slate_lvgl" at pc 0x42012345, image 1a2b3c4d5 (NOT this firmware) — GET /api/v1/coredump`: there is a dump. The quoted name is the task that crashed. `image` is the first characters of the SHA-256 of the `.elf` of the firmware that crashed, followed by `(this firmware)` or `(NOT this firmware)`. A task or image of `unknown` means the dump did not record it.
  - `core dump on flash: <n> B, no summary available — fetch it from GET /api/v1/coredump`: there is a dump and the panel could not summarise it. Download it anyway.
  - `core dump on flash is unreadable (<error>) — GET /api/v1/coredump says so too`: the dump is damaged, or the flash could not be read. Downloading it will be refused.

`NOT this firmware` is normal after a crash: a newly installed firmware that crashes is rolled back to the previous one, so the panel serving the dump is often not running the firmware that produced it.

## Download a core dump

You need a clone of this repository, `bash`, `curl` and `python3`, and the panel's credential: the token `POST /api/v1/session` returns, as described in [Base and authentication](../API.md#base-and-authentication).

```bash
SLATE_TOKEN=<token> tools/coredump/fetch.sh <host> [elf] [output]
```

| Argument | Default | What it is |
|---|---|---|
| `host` | required | The panel's address, name or URL: `192.168.1.42`, `slate-a1b2c3.local` or `http://192.168.1.42`. A panel showing its setup screen answers at `192.168.4.1` on its own network, with the same token. |
| `elf` | `firmware/build/slate.elf` | The `.elf` of the firmware that crashed. `-` downloads the dump and stops. |
| `output` | `firmware/build/coredump.bin` | Where the dump is written. The directory is created if needed. |

The script prints `wrote <output> (<n> bytes)`. A file already at `output` is replaced only when a new dump arrives, so running it against a panel with no dump does not destroy one you downloaded earlier.

Downloading does not delete the dump from the panel. You can download it again until the next crash overwrites it.

## Read it

The `.elf` has to be the one from the firmware that crashed. With any other `.elf` the result still looks like a backtrace, but it walks the wrong functions.

1. Find the image the dump came from in the start-up line above, for example `image 1a2b3c4d5`.
2. Find the matching `.elf`. For a release, it is `slate-<version>.elf` on that version's GitHub Release. For your own build, it is `firmware/build/slate.elf` from the build you installed; `shasum -a 256 firmware/build/slate.elf` starts with the same characters when it matches.
3. Load ESP-IDF's environment (`. $IDF_PATH/export.sh`), which puts `esp-coredump` on your `PATH`, then run `fetch.sh` with that `.elf`. After the download it prints `symbolicating against <file>` and the output of `esp-coredump info_corefile`: the crashed task, its registers and backtrace, and every other task's stack.

If you already have the dump, run the step by hand:

```bash
esp-coredump info_corefile --core firmware/build/coredump.bin --core-format raw slate-<version>.elf
```

## What the dump keeps

- **What is in it:** each task's stack and registers at the moment of the crash, the name of the task that crashed, and the image identity. Global variables and the heap are not in it, but a stack holds whatever its task had there at that moment, and a task answering a request copies the panel's token onto its stack. A dump can therefore contain the token: do not post one publicly, and treat it like the token itself.
- **How long it stays:** across restarts, firmware updates, rollbacks and a factory reset. A crash replaces it with the new crash's dump; there is only ever one. Erasing the flash, for example with the erase option of the flashing page, removes it.
- **Who can read it:** anyone with the panel's token; on the setup network too, but never without the token.

## Outcomes

What `fetch.sh` prints, and what it means:

| Message | Meaning |
|---|---|
| `wrote <output> (<n> bytes)` | The dump is downloaded. |
| `no core dump on http://<host> — nothing has panicked since the partition was last erased` | The panel has no dump. Exit status 1, and any earlier file at `output` is kept. |
| `core dump refused: HTTP 401 unauthorized` | The panel did not accept the token. Get a new one with `POST /api/v1/session`. |
| `core dump refused: HTTP 500 corrupt_coredump` | Something is in the dump's place and fails its check: a crash whose record was not written completely, or leftover data. It cannot be trusted, so the panel does not send it. |
| `core dump refused: HTTP 500 coredump_read_failed` | The panel could not read its flash, or its flash layout has no place for a dump. Try again; if it repeats, the panel's log says which. |
| `core dump refused: HTTP 500 out_of_memory` | The panel had no memory to send the dump. Try again. |
| `could not fetch from http://<host>: curl exit <n>` | The panel did not answer, or the transfer broke off. `18` is a transfer that stopped part-way, `28` a timeout. The dump is still on the panel; try again. |
| `no ELF at <path> — the dump is downloaded; symbolicate it with:` | The `.elf` argument does not exist. The next line is the command to run once you have it. |
| ``esp-coredump is not on PATH — run `. $IDF_PATH/export.sh` first. The dump is downloaded and the command is:`` | Load ESP-IDF's environment and run the command on the next line. |
| `SLATE_TOKEN: set SLATE_TOKEN to the device token (DESIGN.md §4.3)`, after the script's path | `SLATE_TOKEN` is not set. Exit status 1. |

Run with no arguments or more than three, it prints its usage and exits with status 2.

## See also

- [`GET /coredump`](../API.md#get-coredump): the endpoint the script calls.
- [`GET /status`](../API.md#get-status): `reset_reason` and `reboot_count`, which the device panel shows.
- [updates-user.md](updates-user.md): installing firmware and rollback.
- [editor-user.md](editor-user.md): the device panel and the log.
- [diagnostics-technical.md](diagnostics-technical.md): how it works.
