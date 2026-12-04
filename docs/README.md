# Documentation

What lives where. Each fact lives in one of these documents; the others link to it. How to write each kind, and how the check that keeps them current works, is in the [documentation guide](guides/documentation.md).

| Path | What it holds |
|---|---|
| [`features/`](features/README.md) | One user document and one technical document per feature, the list of features with their code, and the ownership map: which document a change to which code must update. |
| [`API.md`](API.md) | Specification of the device API, contract v1: every endpoint, payload, error and WebSocket frame. |
| [`CONFIGURATION.md`](CONFIGURATION.md) | Specification of the dashboard document, `schema` 1: every field, component, binding and validation error. |
| [`DESIGN.md`](DESIGN.md) | The design document: the architecture and the reasoning behind the specifications, by numbered section. Code cites it as `DESIGN.md §N`. |
| [`decisions/`](decisions/README.md) | Decisions, one file per domain, with what was rejected and why, and a generated index to read before deciding anything. |
| [`invariants.md`](invariants.md) | Numbered domain rules, each with the tests that enforce it. |
| [`guides/development.md`](guides/development.md) | Toolchains, building, the build variants, CI, releases and dependency updates. |
| [`guides/testing.md`](guides/testing.md) | Every test suite, how to run it and what it needs, firmware self-tests included. |
| [`guides/documentation.md`](guides/documentation.md) | How to write each kind of document, how the documentation check works and what it cannot catch. |
| [`guides/agent-setup.md`](guides/agent-setup.md) | Runbook for a coding agent taking a panel from a USB cable to a published dashboard. |
| [`guides/agent-workflow.md`](guides/agent-workflow.md) | How a coding agent works the issue backlog: claiming, planning, verifying, committing. |
| [`guides/backlight-dimming.md`](guides/backlight-dimming.md) | How-to: the board modification that lets the backlight dim, and the build that drives it. |
| [`spikes/`](spikes/s1.md) | Records of the M0 spikes S-1 to S-4, with what was measured. |
| [`m1-exit-test.md`](m1-exit-test.md) | Record and procedure of the M1 acceptance test on hardware. |

Outside `docs/`: [`README.md`](../README.md) is the entry point for someone installing a panel, [`CONTRIBUTING.md`](../CONTRIBUTING.md) the rules for a change, [`AGENTS.md`](../AGENTS.md) (with `CLAUDE.md` a symlink to it) the instructions for coding agents and the table of which document a change must update, [`SECURITY.md`](../SECURITY.md) the security policy and [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) every third-party component in a release with its version and licence.
