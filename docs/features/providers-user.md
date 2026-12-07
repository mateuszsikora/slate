# Providers

A provider is the part of the panel that talks to one system your devices live in: Home Assistant, a script of your own, Shelly relays, an Onkyo receiver or the Tuya cloud. Every tile on the dashboard is bound to one provider and one of its resources, written `provider:resource`, for example `ha:light.kitchen`. Each provider reports a status, and the panel and the editor both show it, so you can tell whether a tile shows current values or old ones, and which system to look at when it does not. This document covers what all providers have in common: the five providers, what each status means, where you see it and what to do about it. How to connect and use each one is in its own document.

## The five providers

| Provider id | Called in the editor | On a panel badge | What it is | Document |
|---|---|---|---|---|
| `ha` | `Home Assistant` | `Home Assistant` | one connection from the panel to your Home Assistant | [Home Assistant](home-assistant-user.md) |
| `direct` | `External API` | `External API` | state your own script or Node-RED flow sends to the panel | [External API](direct-user.md) |
| `shelly` | `Shelly` | `Shelly` | the panel reading Shelly relays on your network by itself | [Shelly](shelly-user.md) |
| `onkyo` | `Onkyo` | `Onkyo` | the panel holding a connection to an Onkyo or Integra receiver | [Onkyo](onkyo-user.md) |
| `tuya` | `Tuya` | `Tuya` | the panel driving Tuya and Smart Life devices through the Tuya cloud | [Tuya](tuya-user.md) |

All five are present on every panel, whether you use them or not. A provider you have not set up reports `unconfigured`, which does nothing to the tiles of the others.

## What each status means

A provider has one of six statuses. Each provider's own document says exactly when it enters each one; the meaning below holds for all of them.

| Status | Means | Its tiles | What you can do |
|---|---|---|---|
| `online` | the provider is working | current values; controls work | nothing |
| `degraded` | the provider works, but not entirely: for `direct`, no client is attached to answer taps; for Shelly, Onkyo and Tuya, some devices answer and some do not | current values. Taps on a `direct` tile fail at once. Tiles of devices that do not answer are dimmed, because those devices report themselves unavailable | start the client that answers actions ([External API](direct-user.md)), or check the devices whose tiles are dimmed |
| `unconfigured` | the provider has nothing to work with: no Home Assistant or Tuya credentials, or no Shelly or Onkyo tile on the published dashboard | dimmed, or a placeholder if they never had a value | connect Home Assistant or Tuya in **Integrations**; for Shelly and Onkyo, bind a tile and publish the dashboard |
| `connecting` | the provider is starting or reconnecting | dimmed until it is back | wait; the provider reports the next status by itself |
| `offline` | the provider lost its connection: the panel is off Wi-Fi, or the system or every device it talks to stopped answering | dimmed, last values kept | check the network and the system behind the provider; the panel reconnects by itself |
| `error` | the provider needs you: credentials were refused, a cloud plan expired, or no device has ever answered | dimmed, or a placeholder if they never had a value | read the provider's document; usually fix the credentials, the plan or the device address |

A provider going `offline` or into `error` affects only its own tiles. A Home Assistant outage does not dim tiles fed by Shelly.

## On the panel

### The default bar

A dashboard without its own bar layout shows one connection line at the right of the bar. Only providers that at least one tile uses are listed, by id in capitals:

- `PROVIDERS ONLINE` while every one of them is `online`.
- The providers that are `unconfigured`, `connecting`, `offline` or in `error`, most serious first, for example `TUYA ERROR + SHELLY OFFLINE`, `HA CONNECTING` or `HA UNCONFIGURED`.
- When none of them is in those states but some are `degraded`, those, for example `DIRECT DEGRADED`.

The colours, and how a long line is cut short, are in the "Read the screen" section of [the dashboard document](dashboard-user.md). While the panel is in edit mode the line reads `EDIT MODE` instead.

### Badges

A dashboard with its own bar layout can place a provider badge: the provider's name (or the label you gave it) and a dot. The dot is the accent colour when the provider is `online`; the warning colour when it is `connecting`, `degraded` or in `error`; muted when it is `offline` or `unconfigured`. A badge shows its provider's status whether or not any tile uses it. Placing one is described in [the system bar](../CONFIGURATION.md#the-system-bar).

### Tiles

What a tile shows depends on its own resource and on its provider's status:

- **Current:** the provider is `online` or `degraded` and the device reports itself available. The tile shows live values and its controls work.
- **Unavailable:** the provider is working but the device reports itself unavailable. The tile is dimmed, shows `-` in place of its value, and its controls do not respond.
- **Stale:** the provider is `unconfigured`, `connecting`, `offline` or in `error`. The tile looks the same as an unavailable one, and keeps the last values it had underneath. When the provider comes back, the tile is current again by itself.
- **Never reported:** the provider has not sent this resource since the panel started, for example right after a restart or when the resource does not exist. The tile shows `provider:resource`, such as `shelly:192.168.1.51/switch:0`, so you can find it in the editor.

A tap you make just before a provider disconnects fails at once rather than after the usual three seconds: the tile returns to the device's real state with a brief warning outline. The exact look of each case, and of the other placeholders, is in the "When a device or integration is not available" and "While an action is pending" sections of [the dashboard document](dashboard-user.md).

## In the editor

The editor shows the same statuses, in lower case, in four places:

- **The top bar** lists every provider by its editor name (`External API`, `Home Assistant`, `Tuya`, `Shelly`, `Onkyo`) with a dot: green for `online`, amber for `connecting` or `degraded`, red for `offline` or `error`, grey for `unconfigured`. Hovering over one shows, for example, `Home Assistant: online`.
- **The Device panel** shows each provider as a chip with its name and status, for example `Tuya` `degraded`.
- **The Inspector's Provider list** shows each provider with its status, for example `Home Assistant — online` or `Shelly — unconfigured`. It shows `unknown` when the editor has no status from the panel.
- **Integrations** shows the status as a chip on the `Home Assistant`, `Tuya` and `External API` cards. The Tuya card adds a line under it: `Tuya status: <status>.`, or one of the sentences in [Tuya](tuya-user.md) when the panel knows the cause. Shelly and Onkyo have no card.

When you pick a resource for a tile whose provider is `unconfigured`, the area under **Resource ID** says what to do. For Home Assistant and Tuya it reads `<provider> is not configured on this panel yet. Open Integrations to connect it.`, for example `Home Assistant is not configured on this panel yet. Open Integrations to connect it.` For Shelly and Onkyo there is nothing to connect, and it reads `No <provider> resource on the published dashboard is in use yet. Type its ID above and publish the dashboard. If you already have, check the ID: the panel ignores one it cannot read.`, as [Shelly](shelly-user.md) and [Onkyo](onkyo-user.md) describe.

## See also

- [Home Assistant](home-assistant-user.md), [External API](direct-user.md), [Shelly](shelly-user.md), [Onkyo](onkyo-user.md), [Tuya](tuya-user.md): setting up each provider, and when it enters each status.
- [Dashboard](dashboard-user.md): reading the screen and how tiles look in every case.
- [Editor](editor-user.md): binding tiles to resources and publishing.
- [Providers technical document](providers-technical.md).
