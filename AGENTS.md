# Slate: instructions for coding agents

Slate is firmware for a 7" ESP32-S3 touch panel (`firmware/`, ESP-IDF) and the browser editor the panel serves (`editor/`, React and TypeScript). `CLAUDE.md` is a symlink to this file, so every agent reads the same instructions. Keep it short: reasoning lives in `docs/`, and this file links to it.

- **Rules for a change:** [CONTRIBUTING.md](CONTRIBUTING.md). It wins over this file and over any skill.
- **Opening a pull request:** the `create-pr` skill ([.claude/skills/create-pr/SKILL.md](.claude/skills/create-pr/SKILL.md); Codex finds it through `.agents/skills/create-pr`).
- **Working the issue backlog:** [docs/guides/agent-workflow.md](docs/guides/agent-workflow.md). A panel from a USB cable to a dashboard: [docs/guides/agent-setup.md](docs/guides/agent-setup.md).
- **Building and testing:** [docs/guides/development.md](docs/guides/development.md) and [docs/guides/testing.md](docs/guides/testing.md).
- **Before deciding anything,** read the decisions index, [docs/decisions/README.md](docs/decisions/README.md). The question may be settled, with what was rejected and why.
- **Where each document lives:** [docs/README.md](docs/README.md).

## Documentation contract

Every commit and pull request that changes behaviour lands its documentation in the same change. Removing behaviour removes its documentation. Write what is now true, with real paths, names and defaults, messages quoted verbatim, and `TODO(owner): …` where you are unsure. How to write each kind of document: [docs/guides/documentation.md](docs/guides/documentation.md).

| You changed | You must also update | Rule |
|---|---|---|
| `slate_config`, `slate_ui`, `slate_theme`, `slate_store` | `docs/CONFIGURATION.md` (the format) or `docs/features/dashboard-*.md` (the runtime) | F1 |
| `slate_api`, `slate_ws`, `slate_config_api`, `slate_control_api` | `docs/API.md` | F2 |
| `slate_state`, `slate_action`, `slate_integrations` | `docs/features/providers-*.md` | F3 |
| `slate_ha`, `editor/src/lib/ha.ts` | `docs/features/home-assistant-*.md` | F4 |
| `slate_direct`, `tools/direct/` | `docs/features/direct-*.md` | F5 |
| `slate_shelly` / `slate_onkyo` / `slate_tuya` | `docs/features/shelly-*.md` / `onkyo-*.md` / `tuya-*.md` | F6–F8 |
| `slate_setup`, `slate_wifi`, `slate_mdns` | `docs/features/setup-*.md` | F9 |
| `slate_brightness` | `docs/features/brightness-*.md` | F10 |
| `firmware/main/`, `slate_display`, `slate_touch`, `slate_ch422g`, `slate_time`, `tools/tz/`, `editor/src/generated/` | `docs/features/panel-*.md` | F11 |
| `slate_ota`, `slate_update`, `tools/ota/`, `tools/flasher/`, `flasher/`, `editor/src/lib/update.ts`, `editor/src/ui/UpdatePanel.tsx` | `docs/features/updates-*.md` | F12 |
| `slate_coredump`, `tools/coredump/` | `docs/features/diagnostics-*.md` | F13 |
| the rest of `editor/`, `slate_editor` | `docs/features/editor-*.md` | F14 |
| `firmware/tests/` helpers, fixtures, dependencies and configuration | `docs/features/firmware-testing-*.md` | F15 |
| anything else under `firmware/`, `editor/`, `flasher/`, `tools/` | a **new** `docs/features/<feature>-user.md` or `-technical.md`, and the path added to the map | F0 |
| `.github/workflows/`, `dependabot.yml`, `sdkconfig.ci-*`, `release-notes.md.in` | `docs/guides/development.md`, or `testing.md` if what CI tests changed | C1 |
| `firmware/CMakeLists.txt`, `firmware/cmake/`, `sdkconfig.defaults`, `partitions.csv`, `tools/fonts/`, `tools/editor/` | `docs/guides/development.md` | C2 |
| `editor/package.json`, `flasher/package.json` | `THIRD_PARTY_NOTICES.md` if it ships, otherwise `docs/guides/development.md` | C3 |
| an `idf_component.yml` | `THIRD_PARTY_NOTICES.md` | C4 |
| `tools/docs/` | `docs/guides/documentation.md` or this file | C5 |
| `firmware/main/CMakeLists.txt` | `docs/guides/testing.md` if a self-test flag changed | C6 |

Firmware components are under `firmware/components/`. `*-*.md` means the feature's user or technical document, whichever the change concerns. The source of truth is `RULES` in `tools/docs/check.py`, shown in the [ownership map](docs/features/README.md#ownership-map); this table restates it and nothing checks the restatement.

- Test files, lock files, changes wholly inside a firmware `#ifdef SLATE_<X>_SELFTEST` branch, and a bump of an Action's or an npm dependency's version need no documentation. A version the documentation names is not a plain bump: ESP-IDF, Node, an `idf_component.yml`, React, React-DOM, ESP Web Tools.
- A behaviour change you cannot document from the code (an external service, the hardware) gets a `TODO(owner): …`, not a guess.
- **Verify before you finish:** `python3 tools/docs/check.py`. It names the document each failure needs. CI runs the same check on every pull request and on every push to `main`.
- A decision with alternatives worth keeping goes into `docs/decisions/<domain>.md`, then `python3 tools/docs/decisions_index.py`.
