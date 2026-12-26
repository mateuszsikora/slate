# Run firmware scenarios without a panel

Contributors can exercise Slate's firmware in the esp32tl simulator using network requests, touches and rendered frames. The suite runs locally and is not a CI gate. It has been verified on macOS arm64; other host platforms have not been verified for Slate. It does not open or flash physical hardware.

## Prepare the environment and firmware

From the repository root, with Python 3.11 or newer:

```sh
python3 -m venv build/esp32tl-venv
build/esp32tl-venv/bin/pip install -r firmware/tests/esp32tl/requirements.txt
build/esp32tl-venv/bin/esp32tl runtime prepare
```

The prepared runtime needs no Rust build or harness checkout. esp32tl keeps a separate runtime for each of its versions, so after `requirements.txt` changes the pinned version, run the `pip install` and `runtime prepare` commands again. Until `pip install` runs, the tests still use the old version. Between the two commands, each test errors with `esp32sim: runtime missing: run esp32tl runtime prepare`. Build Slate's default development image using the [development guide](../guides/development.md), including the generated fonts and editor bundle. Tests read `firmware/build`; they do not rebuild it. Rebuild after firmware changes:

```sh
idf.py -C firmware build
```

## Run the suite

From the repository root:

```sh
build/esp32tl-venv/bin/pytest firmware/tests/esp32tl \
  --esp32tl-backend esp32sim -vv \
  --root-logdir=build/esp32tl-logs \
  --junitxml=build/esp32tl-results.xml -o junit_family=legacy \
  --basetemp=build/esp32tl-tmp --esp32tl-show-run
```

Pass a test file or use pytest's `-k` filter to run a subset. For example, append `-k authenticated_websocket_survives` to run the long-session regression. Keep the firmware build step even when running only a subset.

## Read the results

GT911 report retries emit warning logs with the status byte and attempt numbers. Append `--log-cli-level=WARNING` to show these logs even for passing tests.

Unexpected firmware resets fail waits with `UnexpectedReset` and the preceding console output. Test-requested resets and power cycles remain allowed. A separate teardown check rejects panic/assertion/abort output even without a reset.

Pytest reports each scenario as passed, failed or expected to fail. The known PIN-body case reports `429 response truncated before TCP reset on unread PIN body; ownership unresolved`. This is a narrowly matched XFAIL; it does not mean the complete response was received. Append `-k 'pin_lockout and True' --runxfail` to surface the original failure. A separate bodyless case checks lockout and expiry.

The command above writes logs under `build/esp32tl-logs` and JUnit results to `build/esp32tl-results.xml`. The dashboard publication test saves `dashboard.png` in its own directory below `build/esp32tl-tmp`. Pytest clears the supplied `--basetemp` directory on the next run, so copy screenshots elsewhere if they must be retained.

A simulator pass verifies the exercised firmware paths. It does not verify physical display timing, electrical behavior or the remaining stack margin on a real panel. Hardware verification is described in [CONTRIBUTING](../../CONTRIBUTING.md#verifying-and-what-to-do-when-you-cannot).

## See also

- [Harness internals, coverage and limitations](firmware-testing-technical.md).
- [All test suites](../guides/testing.md).
- [Device API](../API.md).
