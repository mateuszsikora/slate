# Updates

How Slate gets onto a panel and how it is replaced later. A new panel is installed once, over a USB cable, from a page in the browser. After that every update goes over WiFi: the panel offers new releases in the editor and installs one when you press the button, or a development build is pushed to it from a computer. A new firmware that does not start properly is undone by the panel on its own. The overview is in the README's [Install](../../README.md#install) and [Updating](../../README.md#updating) sections; this document has the details and every message you can see.

Nothing installs itself. The panel can look for releases on its own, but it never downloads, installs or restarts without a person asking for it.

## Install Slate on a new panel from the browser

You need the board, cable, power and browser listed under [What you need](../../README.md#what-you-need). The page is at <https://mateuszsikora.github.io/slate/> and carries the most recent release; older releases stay on the [Releases page](https://github.com/mateuszsikora/slate/releases).

1. Connect the panel to the computer with a USB-C data cable.
2. Close any program holding the serial port (a serial monitor, the Arduino IDE, `idf.py monitor`).
3. Open the page in Chrome, Edge or another Chromium-based desktop browser and press **Install Slate**.
4. Pick the panel's serial port in the browser's dialog.
5. On a first install the dialog offers to erase the device. Erasing also removes the dashboard, the administrator security settings, External API keys and stored WiFi credentials. On a panel that has never run Slate there is nothing to lose; on one that has, export the dashboard from the editor first, or leave erase unticked to keep everything.
6. When the install finishes, the panel restarts. A panel with no stored WiFi starts first-run setup on its screen; the page does not take part in it. Continue as described in [First run](../../README.md#first-run) and in [setup-user.md](setup-user.md).

Under the button the page shows `Version <version> · release build · release notes and checksums`; the version is read from the files the page installs. It shows `Version unknown` if it could not read them.

The page can say instead of offering the button:

- `This browser cannot open a serial port. Chrome, Edge or another Chromium-based browser on a desktop can; Firefox and Safari do not implement Web Serial, and neither does any browser on iOS.`
- `This page has to be served over HTTPS or from localhost before a browser will allow it near a serial port.`

Reinstalling from the page later, without erasing, keeps the dashboard and settings. Every release also carries the separate images for `esptool`, with their SHA-256 checksums, on the Releases page.

## Update a panel from the editor

The editor's sidebar has a **Firmware updates** section. It appears once the editor has read the panel's update status; it is absent if the panel never answered that request.

1. Read the headline. `Slate 1.0.0 is the current release.` means nothing newer is on offer (or the panel has not looked yet); `Slate 1.1.0 is available.` means a newer release was found.
2. Press **Check now** to look immediately instead of waiting for the daily check. The button reads `Checking…` while the panel looks. The section learns that the check has ended only at its next once-a-minute refresh, so `Checking…` and the disabled buttons can stay for up to a minute after a quick check.
3. Press **Install 1.1.0** (the button names the offered version). The editor asks `Install Slate 1.1.0? The panel downloads the release, verifies its checksum and restarts. The dashboard, credentials and settings are kept.`
4. Confirm. The headline becomes `Downloading and verifying… 42%` with a progress bar, then `Installed. The panel is restarting into the new firmware.` About three seconds later the panel restarts. The section reads the progress every 1.5 seconds only after its once-a-minute refresh has seen the download running, so the bar can sit at 0% for up to a minute first; a download that ends within that minute can restart the panel before the section ever shows `Installed.`
5. When the panel answers again (the section refreshes once a minute), the headline names the new version as the current release.

While a check, a download or a restart is under way, the buttons and the checkbox are disabled. During the download, saving or previewing a dashboard from the editor waits until the panel has redrawn it, which can take much longer than usual. Leave dashboard changes until the panel has restarted.

The panel offers a release only if it is for this board, works with this panel's dashboard format, is served over HTTPS, and is newer than what is running. A panel running a development build is offered every release.

What is kept: the dashboard, administrator security settings, External API keys, Home Assistant and other provider credentials, and WiFi settings. They live outside the firmware and no update touches them.

What the panel itself shows: nothing about updates. Its screen keeps showing the dashboard during the download and then restarts. While the download is written to flash, the screen and touch respond slowly: a change can take a few seconds to appear. If the panel's screen reads `FIRMWARE UPDATE REQUIRED`, its stored dashboard is newer than its firmware; install the newest release as above (see [dashboard-user.md](dashboard-user.md)).

## Turn the daily check on or off

The checkbox **Check for new releases once a day**, under the buttons, controls whether the panel looks on its own. It is on by default.

- On: the panel first looks about a minute after it starts, then once a day. If a look fails it tries again an hour later, or five minutes later if the panel was not yet on a network.
- Off: the panel makes no request on its own. **Check now** and **Install** still work.

The setting is kept on the panel, survives a restart, and returns to on after a factory reset. Turning it back on resumes the schedule without a restart, and the panel looks at once if a day has passed meanwhile.

The note under the checkbox says what applies, for example `Checked 3 h ago. The panel looks once a day and installs nothing on its own.` or `The panel has not checked yet. The daily check is off, so the panel looks only when asked. It installs nothing on its own either way.` The time reads `just now`, `<n> min ago`, `<n> h ago` or `<n> days ago`.

A panel built without an update channel shows only `This firmware was built without an update channel, so the panel never checks for releases. Installing one is tools/ota/upload.sh.` and no buttons.

## Install a build over WiFi with `tools/ota/upload.sh`

For development, or to install a downloaded release image (`slate-<version>.bin` from the Releases page) without the browser. It needs a clone of the repository, `bash`, `curl` and `python3`.

1. Get the panel's credential: `POST /api/v1/session`, with the PIN if one is set, returns it as `token` ([API.md](../API.md#base-and-authentication)).
2. Run, from the repository root:

   ```bash
   SLATE_TOKEN=<credential> tools/ota/upload.sh <host> [image]
   ```

   - `host`: an address (`192.168.1.42`), a name (`slate-a1b2c3.local`) or a full URL (`http://192.168.1.42`). A panel on its setup access point answers at `192.168.4.1`.
   - `image`: defaults to `firmware/build/slate.bin`, the output of `idf.py build` ([development.md](../guides/development.md#putting-a-build-on-a-panel)).

The script checks that the file is an ESP32-S3 firmware image, uploads it (up to 300 s), waits up to 60 s for the panel to come back, and compares the version the panel reports with the one uploaded. A successful run prints:

```
panel at http://192.168.1.42 is running 1.0.0-3-gd81fdc4
uploading slate.bin (1157296 bytes)
accepted into ota_1: 1.0.0-4-g0a1b2c3 — waiting for the reboot
panel is running 1.0.0-4-g0a1b2c3
```

It exits 0 on success, 1 on any failure below, and 2 with a usage text when given no host or too many arguments. While the image arrives the rest of the panel's API does not answer, so the editor may briefly show the panel as unreachable, and the panel's screen and touch respond slowly.

| Message | Meaning |
|---|---|
| `SLATE_TOKEN: set SLATE_TOKEN to the device token (DESIGN.md §4.3)` | No credential in the environment. |
| ``no image at <path> — run `idf.py build` in firmware/ first`` | The image file does not exist. |
| `<path> is not an ESP application image (no 0xE9 magic)` | The file is not firmware. Nothing was sent. |
| `<path> is not an ESP32-S3 image (chip id <id>) — wrong board?` | Firmware for another chip. Nothing was sent. |
| `could not upload to <url>: curl exit <n> — the panel did not take the image, and nothing on it changed unless the connection died mid-transfer` | The panel could not be reached, or the connection broke. |
| `upload refused: HTTP <status> <code>` | The panel refused the image; the code is listed in [API.md](../API.md#post-otaupload). The running firmware is unchanged. `401 unauthorized` is a wrong or missing credential; `409 pending_verify` means the firmware running now has just been installed and is still being checked: wait a minute. |
| `note: the uploaded image reports the same version as the one it replaced, so what follows confirms the panel came back, not which image booted. Commit, or set PROJECT_VER, to tell two builds apart.` | Two builds of the same source carry the same version, so the final check cannot tell them apart. |
| `note: the panel accepted the image but did not report its version, so what follows confirms it came back, not which image booted.` | The panel accepted the image but sent a short answer. |
| `panel came back running <old>, not <new>` | The new image was written but the panel is running the previous one: it was rolled back (next section). |
| `panel did not answer within 60 s of the upload` | The panel did not come back on the same address in time. Look at its screen, or wait: a rollback can take a minute more. |

## When a new firmware does not start

After an update from the editor or from `tools/ota/upload.sh`, the new firmware has 60 seconds from power-on to show that the panel can be reached over the network (on your WiFi, or on its setup access point if the router is away). If it crashes, hangs or never gets that far, the panel restarts into the firmware it was running before, without a cable and without losing anything. A provider such as Home Assistant being down does not count against the new firmware.

What you see after a rollback:

- `tools/ota/upload.sh` prints `panel came back running <old>, not <new>` and exits 1, or `panel did not answer within 60 s of the upload` if the rollback took longer than its wait.
- The editor says nothing about it: the headline names the old version as `Slate <old> is the current release.`, and the release is offered again at the next check. Installing it again repeats the same attempt.

Why the firmware failed is in the panel's crash report, if it crashed; see [diagnostics-user.md](diagnostics-user.md).

## Messages in the Firmware updates section

A problem with the last check or install is shown below the headline and stays until the next check or install starts. An offer the panel already had stays on screen through a failure to reach the server; it is withdrawn when the server answers that it no longer publishes it.

| Message | Cause, and what to do |
|---|---|
| `The panel is not on a network, so it could not check.` | The panel was not connected to WiFi. With the daily check on, it tries again in five minutes; with it off, only when asked. |
| `The update server did not answer.` | The server could not be reached or answered with an error. With the daily check on, the panel tries again in an hour; with it off, it does not try again by itself. **Check now** tries at once. |
| `The update channel has no release published yet.` | Nothing is published on the channel. Not a fault. |
| `That release is no longer published. The panel is looking for the current one.` | A newer release replaced the one offered. The panel checks again by itself; install the version it then offers. |
| `The update server answered with something that is not a Slate manifest.` | The server's answer was not a valid release description. |
| `That channel publishes firmware for a different board.` | The release is not for this panel's board. |
| `That release needs a newer configuration format than this firmware supports.` | The release no longer supports the dashboard format this panel's firmware uses, so the panel will not install it. `TODO(maintainer): the supported way onto such a release.` |
| `The channel tried to serve the image over plain HTTP, and was refused.` | The release or a redirect pointed outside HTTPS. |
| `The download stopped before the image was complete.` | The download broke off, took over ten minutes, or the server did not say how large the image is. Press **Install** again. |
| `The downloaded image did not match the checksum in the manifest, and was discarded.` | The download was damaged or altered. The running firmware is unchanged. |
| `What the channel served is not firmware for this board.` | The downloaded file is not ESP32-S3 firmware. |
| `The image the channel served is not the version its manifest promised.` | The published release is inconsistent. Also shown when the offer changed between your click and the install: press **Check now** and try again. |
| `The panel refused the downloaded image as damaged.` | The image failed the panel's own check. |
| `The release does not fit this panel’s firmware slot.` | The image is too large for this panel. |
| `This panel has no second firmware slot to install into.` | The panel's flash layout has no room for an update; reinstall from the browser page. |
| `The firmware running now is still being verified. Try again in a minute.` | The current firmware was installed less than a minute ago and has not yet passed its start-up check. |
| `The panel could not write the image to flash.` | A flash write failed on the panel. |
| `The panel ran out of memory during the update.` | Restart the panel and try again. |
| `There is nothing to install.` | No release is on offer. |
| `The panel is already checking or installing.` | Another check or install was running. |
| `This firmware was built without an update channel.` | This build cannot check for releases; use `tools/ota/upload.sh`. |
| `The panel could not save that setting.` | The daily-check setting could not be stored. |
| `The panel did not answer.` | The editor could not reach the panel when you pressed a button. |
| `The panel did not accept that request.` | The panel refused the request without a reason the editor recognises. |
| `The last update job failed: <code>.` | A failure this editor has no sentence for; the code is shown as the panel sent it. |

Six more sentences exist for malformed requests, which this editor does not send: `The panel refused that request: it carried a body the route does not take.`, `The request did not reach the panel in one piece.`, `The panel could not read that request as JSON.`, `That request did not name a version the panel could read.`, `The panel refused that request: the route needs a body and there was none.` and `That request did not say whether the daily check should be on or off.`

## See also

- [updates-technical.md](updates-technical.md): how checking, installing, the upload and rollback work.
- [README: Updating](../../README.md#updating): the overview, and the same four operations from `curl`.
- [API.md: Firmware updates](../API.md#firmware-updates) and [`POST /ota/upload`](../API.md#post-otaupload): the endpoints.
- [setup-user.md](setup-user.md): what happens after a fresh install.
