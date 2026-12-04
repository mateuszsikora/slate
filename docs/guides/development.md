# Development

For anyone who builds Slate from source, changes its build, or changes what CI and the release workflow do. How to run the tests is in [testing.md](testing.md); what a change must update in the documentation is in [documentation.md](documentation.md).

## Toolchains

| Tool | Version | Used for |
|---|---|---|
| ESP-IDF | v5.5.5 | the firmware. CI builds in the `espressif/idf:v5.5.5` container, and every flash-size figure in [`docs/spikes/s3.md`](../spikes/s3.md) was measured on it. Install it with Espressif's [getting-started guide](https://docs.espressif.com/projects/esp-idf/en/v5.5.5/esp32s3/get-started/), then `. $HOME/esp/esp-idf/export.sh` in the shell you build from. `idf.py` is not on `PATH` until you do. |
| Node.js | 24 | the editor, its tests (TypeScript run directly by `node --test`), the font generator and the flashing page. |
| Python | 3 | the scripts in `tools/`, the font generator among them. ESP-IDF installs one, but the scripts use it on their own account. |

Nothing else is needed on the host, and none of it on the device.

## Generated inputs

Two inputs to the firmware build are generated and gitignored rather than committed, because nobody can review either in a diff: the LVGL fonts (about 1.1 MB of C per revision) and the editor bundle (a few hundred KB of minified JavaScript). **A clean checkout cannot build the firmware until both exist**; without them the build stops and names the script to run. In this order:

```bash
tools/fonts/generate.sh          # → firmware/components/slate_theme/assets/
tools/editor/build.sh            # → editor/dist/index.html
cd firmware && idf.py build      # → firmware/build/slate.bin
```

The first two need network access on their first run: `generate.sh` downloads pinned releases of Inter and Material Design Icons and verifies their SHA-256, and `build.sh` runs `npm ci`. Both are idempotent. Re-run them after changing `tools/fonts/icons.txt` or anything under `editor/src`. `generate.sh` fails when `icons.txt` names an icon the pinned release does not carry.

The timezone tables are generated too, but committed: `tools/tz/generate.sh` writes `firmware/components/slate_time/slate_time_zones.inc` and `editor/src/generated/timezones.ts` from the host's zoneinfo, and both outputs go into the same commit. The script's header says why these are committed when the fonts are not.

## Building the firmware

`idf.py build` in `firmware/` produces the development image, `firmware/build/slate.bin`, optimised for debugging (`-Og`), and ends by printing its size against the 6 MB application slot.

`firmware/sdkconfig` is generated and gitignored. `firmware/sdkconfig.defaults` is the file under version control, and ESP-IDF reads it only when no `sdkconfig` exists. **If a configuration change seems to have no effect, delete `firmware/sdkconfig` and build again.**

The other variants each get their own build directory and their own `sdkconfig`, so that one cannot silently rebuild another's configuration:

| Variant | Command, in `firmware/` |
|---|---|
| release (`-Os`, what a release ships) | `idf.py -B build-release -DSDKCONFIG=build-release/sdkconfig -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;../.github/sdkconfig.ci-release" build` |
| backlight PWM, for a board modified as in [backlight-dimming.md](backlight-dimming.md) | `idf.py -B build-pwm -DSDKCONFIG=build-pwm/sdkconfig -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;../.github/sdkconfig.ci-pwm" build` |
| a self-test | see [testing.md](testing.md#firmware-self-tests) |

Firmware dependencies are ESP-IDF components declared in each `idf_component.yml` and resolved into `firmware/dependencies.lock`, which is committed. A build that re-solves the lock rewrites it; commit the result, because CI fails a build whose lock changed. `THIRD_PARTY_NOTICES.md` names every library in the image with its version, so a dependency change edits it too.

The editor bundle is compressed into the image, and the build fails when it exceeds its budget; the [editor's technical document](../features/editor-technical.md#configuration) has the number and the files that enforce it.

## Working on the editor

The editor needs no ESP-IDF, but it needs a panel to talk to, because the device is the only renderer (ADR-5). In `editor/`:

```bash
SLATE_DEVICE=192.168.1.42 npm run dev
```

serves the editor from this machine and proxies `/api` to the panel; the default when `SLATE_DEVICE` is not set, and what the bundle budget is, are in the [editor's technical document](../features/editor-technical.md#configuration). `npm run check` is only the type check. `tools/editor/build.sh` (type check and `vite build` into one file) is what CI runs.

## Putting a build on a panel

The first flash is over a cable, because a blank device has no network:

```bash
cd firmware
idf.py -p /dev/cu.usbmodem<...> flash monitor   # macOS
idf.py -p /dev/ttyACM0 flash monitor            # Linux
```

`monitor` prints the boot log, the device name and its address once WiFi is up. Leave it with `Ctrl-]`. After that, `tools/ota/upload.sh` installs a build over WiFi; the README's [Updating](../../README.md#updating) says how, and what it does and does not check.

`tools/flasher/build.sh <version> [build-dir] [out-dir]` assembles the browser flashing page against a built directory, by default into `flasher/dist`. The manifest's offsets come from the build's own `flash_project_args` and are checked against `firmware/partitions.csv`. `python3 -m http.server --directory flasher/dist` serves it; Web Serial is allowed from `localhost`, anywhere else it needs HTTPS.

## CI

`.github/workflows/ci.yml` runs on every pull request and on every push to `main`, with no path filters: a workflow skipped by a path filter leaves its required check pending for ever. Its jobs:

| Job | What it does |
|---|---|
| `fonts` | runs `tools/fonts/generate.sh`, cached on `generate.sh` and `icons.txt`, and reports each font's source size. |
| `editor` | `tools/editor/build.sh`, then `npm test` in `editor/`, and reports the gzipped bundle against its budget without failing on it. |
| `firmware (development)`, `firmware (release)` | build both variants in the `espressif/idf:v5.5.5` container with ccache; check that `dependencies.lock` did not change and that the variant's optimisation level is the intended one; report the image size against the application slot. The development leg also compiles the self-tests listed in the workflow, together with the PWM variant. |
| `flasher` | assembles the flashing page and the update manifest from the release image with `tools/flasher/build.sh 0.0.0-ci`. |
| `docs` | runs the documentation check's own tests, then `tools/docs/check.py`: on a pull request against its base, on a push to `main` only the integrity checks. See [documentation.md](documentation.md#how-the-check-works). |
| `ci` | the gate. It fails when any job above failed or was cancelled. **It is the only required check** on `main`; the jobs are not required one by one, because a matrix leg renamed by a matrix change would block every merge. |

A green `ci` proves that the image links, not that the panel works.

## Releases

Pushing a tag `v<version>` runs `.github/workflows/release.yml`: it builds the release image from the tag, publishes a GitHub Release with the images, their SHA-256 checksums, the `.elf` and the `.map`, and deploys the flashing page and the update manifest (`ota/manifest.json`) to GitHub Pages. The release notes are the titles of the pull requests merged since the previous tag, filled into `.github/release-notes.md.in`; there is no `CHANGELOG.md`. The workflow's header comment lists what it deliberately does not do.

## Dependency updates

`.github/dependabot.yml` watches the npm trees in `editor/` and `flasher/` and the Actions in the workflows, weekly. In `editor/`, `react` and `react-dom` come in their own group, because `THIRD_PARTY_NOTICES.md` names their versions, as it does ESP Web Tools'; a bump to any of them edits the notices in the same pull request. Dependabot does not watch the ESP-IDF components or the `espressif/idf` container: the lock check in CI guards the first, and the second moves only when somebody decides to re-measure.

## Hooks

The repository installs no git hooks. The documentation check runs in CI, on pull requests and on pushes to `main`, not as a hook, for the reason in [documentation.md](documentation.md#how-the-check-works).
