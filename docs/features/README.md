# Features

Each feature has two documents in this directory. `<feature>-user.md` says what a user can do and what they see; `<feature>-technical.md` says how it works, for whoever changes it. How to write each is in [the documentation guide](../guides/documentation.md). Firmware components are named by their directory under `firmware/components/`.

| Feature | User document | Technical document | Code |
|---|---|---|---|
| Dashboard: the configuration document, its parser and storage, the UI runtime, components and themes | [`dashboard-user.md`](dashboard-user.md) | [`dashboard-technical.md`](dashboard-technical.md) | `slate_config`, `slate_ui`, `slate_theme`, `slate_store` |
| Device API: the HTTP and WebSocket contract; its specification is [`API.md`](../API.md) | [`API.md`](../API.md) | [`API.md`](../API.md) | `slate_api`, `slate_ws`, `slate_config_api`, `slate_control_api` |
| Providers: the provider boundary, the state store, the action bus and External API keys | [`providers-user.md`](providers-user.md) | [`providers-technical.md`](providers-technical.md) | `slate_state`, `slate_action`, `slate_integrations` |
| Home Assistant: the Home Assistant provider and the editor's entity picker | [`home-assistant-user.md`](home-assistant-user.md) | [`home-assistant-technical.md`](home-assistant-technical.md) | `slate_ha`, `editor/src/lib/ha.ts` |
| External API: the `direct` provider and its reference client | [`direct-user.md`](direct-user.md) | [`direct-technical.md`](direct-technical.md) | `slate_direct`, `tools/direct/` |
| Shelly: the Shelly provider | [`shelly-user.md`](shelly-user.md) | [`shelly-technical.md`](shelly-technical.md) | `slate_shelly` |
| Onkyo: the Onkyo/Integra eISCP provider | [`onkyo-user.md`](onkyo-user.md) | [`onkyo-technical.md`](onkyo-technical.md) | `slate_onkyo` |
| Tuya: the Tuya cloud provider | [`tuya-user.md`](tuya-user.md) | [`tuya-technical.md`](tuya-technical.md) | `slate_tuya` |
| Setup: first run, the setup access point, Wi-Fi and mDNS | [`setup-user.md`](setup-user.md) | [`setup-technical.md`](setup-technical.md) | `slate_setup`, `slate_wifi`, `slate_mdns` |
| Brightness: the backlight schedule and inactivity policy | [`brightness-user.md`](brightness-user.md) | [`brightness-technical.md`](brightness-technical.md) | `slate_brightness` |
| Panel: boot, the display and backlight, touch, the clock and time zones | [`panel-user.md`](panel-user.md) | [`panel-technical.md`](panel-technical.md) | `firmware/main/`, `slate_display`, `slate_touch`, `slate_ch422g`, `slate_time`, `tools/tz/`, `editor/src/generated/` |
| Updates: installing firmware: the flashing page, release updates, development OTA and rollback | [`updates-user.md`](updates-user.md) | [`updates-technical.md`](updates-technical.md) | `slate_ota`, `slate_update`, `tools/ota/`, `tools/flasher/`, `flasher/`, `editor/src/lib/update.ts`, `editor/src/ui/UpdatePanel.tsx` |
| Diagnostics: core dumps off the panel | [`diagnostics-user.md`](diagnostics-user.md) | [`diagnostics-technical.md`](diagnostics-technical.md) | `slate_coredump`, `tools/coredump/` |
| Editor: the browser editor the panel serves | [`editor-user.md`](editor-user.md) | [`editor-technical.md`](editor-technical.md) | `editor/` except the files above, `slate_editor` |
| Firmware testing: local simulator scenarios and their harness | [`firmware-testing-user.md`](firmware-testing-user.md) | [`firmware-testing-technical.md`](firmware-testing-technical.md) | `firmware/tests/` |

The device API and the dashboard format are specifications as well as features, so [`API.md`](../API.md) and [`CONFIGURATION.md`](../CONFIGURATION.md) own them; the dashboard's technical document covers the runtime behind the format.

## Ownership map

Which document a change must update. A rule fails when a changed path matches its source pattern and no changed path matches its documentation pattern; `tools/docs/check.py` evaluates it. `RULES` in that script is the source of truth, and the check fails when this table differs from it. `\|` in a cell stands for `|`.

| # | source path regex | doc path regex | message |
|---|---|---|---|
| F1 | `^firmware/components/(slate_config\|slate_ui\|slate_theme\|slate_store)/` | `^docs/(CONFIGURATION\.md\|features/dashboard-(user\|technical)\.md)$` | Dashboard configuration or runtime changed: update docs/CONFIGURATION.md (the format) or docs/features/dashboard-technical.md (the runtime) |
| F2 | `^firmware/components/(slate_api\|slate_ws\|slate_config_api\|slate_control_api)/` | `^docs/API\.md$` | Device API changed (routes, payloads, errors, WebSocket frames): update docs/API.md |
| F3 | `^firmware/components/(slate_state\|slate_action\|slate_integrations)/` | `^docs/features/providers-(user\|technical)\.md$` | Provider boundary, state store or action bus changed: update docs/features/providers-technical.md |
| F4 | `^(firmware/components/slate_ha/\|editor/src/lib/ha\.ts$)` | `^docs/features/home-assistant-(user\|technical)\.md$` | Home Assistant provider changed: update docs/features/home-assistant-user.md or docs/features/home-assistant-technical.md |
| F5 | `^(firmware/components/slate_direct/\|tools/direct/)` | `^docs/features/direct-(user\|technical)\.md$` | External API (direct) provider changed: update docs/features/direct-user.md or docs/features/direct-technical.md |
| F6 | `^firmware/components/slate_shelly/` | `^docs/features/shelly-(user\|technical)\.md$` | Shelly provider changed: update docs/features/shelly-user.md or docs/features/shelly-technical.md |
| F7 | `^firmware/components/slate_onkyo/` | `^docs/features/onkyo-(user\|technical)\.md$` | Onkyo provider changed: update docs/features/onkyo-user.md or docs/features/onkyo-technical.md |
| F8 | `^firmware/components/slate_tuya/` | `^docs/features/tuya-(user\|technical)\.md$` | Tuya provider changed: update docs/features/tuya-user.md or docs/features/tuya-technical.md |
| F9 | `^firmware/components/(slate_setup\|slate_wifi\|slate_mdns)/` | `^docs/features/setup-(user\|technical)\.md$` | First run, Wi-Fi or mDNS changed: update docs/features/setup-user.md or docs/features/setup-technical.md |
| F10 | `^firmware/components/slate_brightness/` | `^docs/features/brightness-(user\|technical)\.md$` | Brightness schedule changed: update docs/features/brightness-user.md or docs/features/brightness-technical.md |
| F11 | `^(firmware/main/\|firmware/components/(slate_display\|slate_touch\|slate_ch422g\|slate_time)/\|tools/tz/\|editor/src/generated/)` | `^docs/features/panel-(user\|technical)\.md$` | Boot, display, touch or clock changed: update docs/features/panel-user.md or docs/features/panel-technical.md |
| F12 | `^(firmware/components/(slate_ota\|slate_update)/\|tools/(ota\|flasher)/\|flasher/\|editor/src/(lib/update\.ts\|ui/UpdatePanel\.tsx)$)` | `^docs/features/updates-(user\|technical)\.md$` | Installing or updating firmware changed: update docs/features/updates-user.md or docs/features/updates-technical.md |
| F13 | `^(firmware/components/slate_coredump/\|tools/coredump/)` | `^docs/features/diagnostics-(user\|technical)\.md$` | Core dumps or diagnostics changed: update docs/features/diagnostics-user.md or docs/features/diagnostics-technical.md |
| F14 | `^(editor/(?!src/lib/(ha\|update)\.ts$\|src/ui/UpdatePanel\.tsx$\|src/generated/)\|firmware/components/slate_editor/)` | `^docs/features/editor-(user\|technical)\.md$` | Editor changed: update docs/features/editor-user.md or docs/features/editor-technical.md |
| F15 | `^firmware/tests/` | `^docs/features/firmware-testing-(user\|technical)\.md$` | Firmware test infrastructure changed: update docs/features/firmware-testing-user.md or docs/features/firmware-testing-technical.md |
| F0 | `^(firmware/\|editor/\|flasher/\|tools/)` | `^docs/features/[^/]+-(user\|technical)\.md$` | Code that no rule owns changed: add its feature documents (docs/features/<feature>-user.md and -technical.md) and add the path to RULES in tools/docs/check.py and to the map in docs/features/README.md |
| C1 | `^\.github/(workflows/\|dependabot\.yml$\|sdkconfig\.ci-\|release-notes\.md\.in$)` | `^docs/guides/(development\|testing)\.md$` | CI or release automation changed: update docs/guides/development.md, or docs/guides/testing.md if what CI tests changed |
| C2 | `^(firmware/(CMakeLists\.txt\|cmake/\|sdkconfig\.defaults$\|partitions\.csv$)\|tools/(fonts\|editor)/)` | `^docs/guides/development\.md$` | Build configuration or asset generation changed: update docs/guides/development.md |
| C3 | `^(editor\|flasher)/package\.json$` | `^(THIRD_PARTY_NOTICES\.md\|docs/guides/development\.md)$` | An npm dependency changed: update THIRD_PARTY_NOTICES.md if it ships to users, otherwise docs/guides/development.md |
| C4 | `^firmware/(main\|components/[^/]+)/idf_component\.yml$` | `^THIRD_PARTY_NOTICES\.md$` | A firmware dependency changed: update THIRD_PARTY_NOTICES.md, which names every library in the image with its version |
| C5 | `^tools/docs/` | `^(docs/guides/documentation\.md\|AGENTS\.md)$` | The documentation check changed: update docs/guides/documentation.md or the contract in AGENTS.md |
| C6 | `^firmware/main/CMakeLists\.txt$` | `^docs/guides/testing\.md$` | The firmware's build knobs changed: update docs/guides/testing.md if a self-test flag was added, removed or renamed |

How to read it:

- **F0 is the catch-all.** A path under `firmware/`, `editor/`, `flasher/` or `tools/` that no other rule owns needs a *new* feature document, a file added on the branch or not yet tracked. An edit to an existing document does not count. Then add the path to `RULES` and to this table.
- **A path with several owners** (`editor/package.json` is F14's and C3's) is satisfied by the documentation of any of them. Review checks that the right one was updated.
- **Carve-outs.** F14 owns all of `editor/` except the files F4, F11 and F12 claim, so a new editor file is owned from its first line. The carve-outs are by name: a new Home Assistant or update file in `editor/src/` belongs to F14 until somebody moves it.
- **`.github/` is by name.** C1 lists what it owns there; a new file elsewhere under `.github/` matches no rule until somebody adds one.

### Left out on purpose

These need no documentation of their own and match no rule:

- test files: `editor/tests/`, `*.test.*` and `*.spec.*`, `test_*.py` nested under `test/` or `tests/`, `tools/*/test_*.py`, and changes wholly inside the test branch of a firmware `#ifdef SLATE_<X>_SELFTEST` in a `.c` or `.h` file;
- lock files: `editor/package-lock.json`, `flasher/package-lock.json`, `firmware/dependencies.lock`;
- pure version bumps of an Action or an npm dependency the documentation does not cite;
- the licence: `LICENSE`, `LICENSES/`; and `.gitignore`;
- files that are documentation or rules themselves: `docs/`, `README.md`, `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `THIRD_PARTY_NOTICES.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/ISSUE_TEMPLATE/`, and the agent tooling in `.claude/` and `.agents/`.
