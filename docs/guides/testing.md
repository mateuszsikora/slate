# Testing

For anyone who changes code here and has to say how it was verified. It lists every test suite, the command that runs it and what it needs. What a pull request has to show for each kind of change is in [`CONTRIBUTING.md`](../../CONTRIBUTING.md#verifying-and-what-to-do-when-you-cannot); how to build what is tested is in [development.md](development.md).

## The suites

| Suite | Command | Needs | Runs in CI |
|---|---|---|---|
| Editor | `npm test` in `editor/` | Node.js 24. No panel. | yes, in the `editor` job |
| External API reference client | `python3 -m unittest discover -s tools/direct -p 'test_*.py'` | Python 3 | no |
| Documentation check | `python3 -m unittest discover -s tools/docs -p 'test_*.py'` | Python 3 and git | yes, the `docs` job |
| Firmware scenarios (esp32tl) | `build/esp32tl-venv/bin/pytest firmware/tests/esp32tl --esp32tl-backend esp32sim` | Prepared runtime and a built development image; [setup](../features/firmware-testing-user.md). No panel. | no |
| Firmware self-tests | a self-test build, flashed, and its boot log read | ESP-IDF and a panel | compiled only, 13 of 18 |
| Milestone acceptance | the procedure in [m1-exit-test.md](../m1-exit-test.md) | a panel | no |

## Editor tests

`editor/tests/*.test.ts`, run by `node --test`, which executes the TypeScript directly; there is no build step and no test framework beyond Node's own. Each file imports the module it tests from `editor/src/lib/`. Three of them also read files outside `editor/`, so a change there can fail an editor test:

| Test file | Covers | Also reads |
|---|---|---|
| `bar.test.ts` | system bar geometry and bound bar items (`src/lib/bar.ts`) | |
| `ha.test.ts` | the Home Assistant entity picker (`src/lib/ha.ts`) | `firmware/components/slate_ha/slate_ha_entities.c` and `docs/CONFIGURATION.md`: the `binary_sensor` phrasings and `device_class` icons the document lists must be exactly the firmware's |
| `settings.test.ts` | timezone selection (`src/lib/settings.ts`) | `firmware/components/slate_time/slate_time_zones.inc`: the editor's list must be exactly the firmware's |
| `tuya.test.ts` | the Tuya catalog, provider states and the picker's polling of a loading catalog (`src/lib/api.ts`, `src/lib/providers.ts`) | |
| `update.test.ts` | the firmware update panel's wording and progress | `firmware/components/slate_update/slate_update.c`: every failure it can report must have a sentence |

## Python tests

`tools/direct/test_agent.py` covers the in-memory cover model of the External API reference client, `tools/direct/agent.py`, and its session and reconnect logic against a fake panel on a loopback port. `tools/docs/test_check.py` and `tools/docs/test_decisions_index.py` cover the documentation check and the decisions index generator; they build temporary git repositories, and one of them runs the integrity checks on this repository. Both suites use only the standard library's `unittest`.

## Firmware self-tests

For host-driven firmware scenarios with simulated peripherals, use the [esp32tl suite](../features/firmware-testing-user.md). Its [technical document](../features/firmware-testing-technical.md#tests) lists covered paths and limitations. The self-tests below are separate and run on a panel.

The firmware's tests are compiled into the components they test, inside `#ifdef SLATE_<X>_SELFTEST` blocks, because most of what they test is `static`. Each runs at boot when its flag is defined and logs one line per check and then a summary such as `selftest: 32 checks, 0 failure(s)`; the exact summary wording differs between components. The comment at the top of `firmware/main/CMakeLists.txt` lists the flags with what each one exercises, except `SLATE_SETUP_SELFTEST` and `SLATE_WS_SELFTEST`. `SLATE_SETUP_SELFTEST` is defined and described in `firmware/components/slate_setup/CMakeLists.txt`. `SLATE_WS_SELFTEST` has no description in either file; it runs `slate_ws_selftest()` in `firmware/components/slate_ws/slate_ws.c`, which checks the WebSocket server's invariants that need no external client.

Build each self-test in a directory of its own, then install it:

```bash
cd firmware
idf.py -B build-selftest-onkyo -DSDKCONFIG=build-selftest-onkyo/sdkconfig -DSLATE_ONKYO_SELFTEST=1 build
SLATE_TOKEN=<credential> ../tools/ota/upload.sh <panel> build-selftest-onkyo/slate.bin
```

and read the boot log over USB (`idf.py monitor`) or over the network through the WebSocket's log stream ([API.md](../API.md#websocket)).

Three traps, each of which has cost a measurement:

- **An empty value does not turn a self-test off.** The components test `if(DEFINED SLATE_<X>_SELFTEST)`, so `-DSLATE_<X>_SELFTEST=` leaves it defined, CMake's cache keeps it, and the image goes on running tests at every boot. Never build a self-test in `build/`; `grep SELFTEST firmware/build/CMakeCache.txt` shows whether one is there.
- **Self-tests pile up in a shared directory.** Building one flag and then another in the same directory gives an image with both, and its summary no longer speaks for one component. One directory per flag.
- **CI compiles 13 of the 18.** The `firmware (development)` job compiles the self-tests its workflow lists; `SLATE_ONKYO_SELFTEST`, `SLATE_SHELLY_SELFTEST`, `SLATE_STORE_SELFTEST`, `SLATE_TIME_SELFTEST` and `SLATE_OTA_ROLLBACK_SELFTEST` are in no CI build. Compiling is all CI does with any of them: none runs without a panel.

Put the panel back on a build without self-tests when you are done.
