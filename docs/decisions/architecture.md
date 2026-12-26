# Architecture

The decisions that shape the whole system, and the scope that was put off. ADR-1 to ADR-6 keep the numbers they had in [`DESIGN.md` §1](../DESIGN.md#1-architecture-decisions), and `ADR-N` cited anywhere in the code or the documents refers to them. They are written down so the discussion does not reopen; a change to one needs an issue behind it ([CONTRIBUTING.md](../../CONTRIBUTING.md)).

The postponed decisions come after the ADRs, in the order each is likely to become the limiting factor.

## ADR-1: Firmware is fixed, the UI is data

Status: decided (#42)

One binary per board model. The UI definition arrives from outside as JSON and is parsed at runtime.

Consequence: no layout can be hardcoded. Every component must be built dynamically from a description and destroyed without leaking memory. This constraint shapes the entire runtime.

**Rejected:** describing the dashboard in the firmware's own build, as ESPHome does, because every layout change then means validation, compilation and flashing a full image, which is the wrong loop for something rearranged several times a day ([`DESIGN.md` §0](../DESIGN.md#0-motivation)).

## ADR-2: Semantic components, not primitives

Status: decided (#42)

Configuration says `"type": "light"`, not "a button 180×80 with a label".

Consequence: improving a component in firmware improves every user's dashboard without touching their configuration. The design system ships over OTA, which makes OTA critical infrastructure rather than a convenience.

Second consequence: anything not anticipated cannot be built. This is intentional.

**Rejected:** a configuration of LVGL primitives with positions and sizes, as openHASP has, because it gives total freedom and turns every user into a UI designer ([`DESIGN.md` §0](../DESIGN.md#0-motivation)).

## ADR-3: Integrations are providers behind a neutral core

Status: decided (#42), made provider-neutral in #77

The UI runtime does not know Home Assistant, MQTT or any other automation protocol. It consumes normalized resource state and emits semantic actions through a narrow provider interface. The bundled `direct` provider, the Home Assistant provider, the Shelly provider, the Onkyo provider and the Tuya cloud provider implement that interface.

Consequence: a component asks to `toggle` a light; it never constructs a Home Assistant `call_service` frame. Adding another system means writing an adapter, not forking the component library or the configuration parser. Home Assistant is the first production integration, not a runtime dependency.

Integrations still terminate on the device. The browser talks exclusively to the device, and provider credentials remain there. The Home Assistant token never passes through the browser after initial entry. CORS is configured on the device, where we have control, and the editor works with no backend of any kind.

**Rejected:** a runtime that speaks Home Assistant itself, because each further system would then mean forking the component library or the configuration parser. **Rejected:** a browser that talks to the automation system, because provider credentials would then leave the device.

## ADR-4: The device API is a public contract

Status: decided (#42)

Rather than requiring a Home Assistant add-on, the device exposes a documented, versioned API. The bundled editor is its first client, not its only one. The contract is [`API.md`](../API.md).

Consequence: anyone can build an alternative frontend, generate configuration from a script, write a CLI, or integrate a system other than Home Assistant. A HACS integration is a later convenience layer, never a dependency.

**Rejected:** requiring a Home Assistant add-on, because an add-on runs only on Home Assistant OS or Supervised installations and ties every other client to Home Assistant.

## ADR-5: The screen is the preview

Status: decided (#42)

There is no second renderer. The editor shows an abstract grid for arranging tiles; the result is viewed on the device in edit mode.

Consequence: preview divergence is impossible by construction. No Emscripten build, no pixel-parity maintenance, no duplicated font pipeline. A remote mirror is postponed: see [the remote preview](#a-remote-preview-is-a-snapshot-of-the-screen-and-waits).

**Rejected:** a second renderer in the browser, an Emscripten build of the UI, because its preview could diverge from the screen, and keeping it in step means pixel-parity maintenance and a duplicated font pipeline.

## ADR-6: Assets are compiled into the firmware

Status: decided (#42)

A curated set of icons and fonts ships in the binary. Nothing is fetched over HTTP.

Consequence: no asset versioning, cache invalidation or flash management. New icons arrive via OTA alongside the components that need them.

**Rejected:** fetching icons and fonts over HTTP, because it brings asset versioning, cache invalidation and flash management. It is postponed rather than ruled out: see [the asset manager](#icons-and-fonts-stay-built-in-until-the-set-stops-sufficing).

## Delivery confirms an action whose state is already reported

Status: decided (#216)

A cover's stop button no longer also needs the cover to be reported moving: it is enabled whenever the cover advertises `stop`, under the same conditions as every other control (the resource is current and nothing is pending on it; [dashboard-technical.md](../features/dashboard-technical.md#actions)). Tuya never reports motion, and neither does an assumed-state Home Assistant cover, so a stop gated on reported motion could never be pressed on them. A stop sent to a cover reported at rest then has to end quietly. The action bus confirms a stateful action only by a snapshot (§5.3), and a provider has no new state to report: the Home Assistant provider reads `subscribe_entities`, which sends an entity only when its state or attributes change, and a Tuya cover reads `idle` before and after. Without an exception the tile would pulse for 3 s and then show a failure. TODO(owner): confirm on a real Home Assistant cover that `stop_cover` at rest sends nothing through `subscribe_entities`.

So when a successful result arrives and the confirmed state already reports everything the action asks for, motion included, the result confirms it. The check is made at that moment against the current confirmed state, not at dispatch. This is a statement about the reported state, not the physical one: a Tuya cover still travelling reads `idle`, so its stop is confirmed by delivery whether or not the motor stopped. Every other stateful action still waits for a snapshot.

**Rejected:** a capability saying whether a provider reports motion, so that stop could stay disabled at rest where motion is known, because it would add a field to §5.2's normalized capabilities to switch one button off, and an assumed-state cover would still need the always-enabled stop. **Rejected:** creating no pending state for such an action, because the tap would then show nothing until the provider answers, and a refusal could not revert anything. **Rejected:** keeping stop disabled while the cover is at rest, because that is what left Tuya covers with a stop that can never be tapped (#208).

## A small refused body is read before the connection closes

Status: decided (#222)

The panel answers HTTP from one task, so a refusal cannot wait for whatever body the client announced: esp_http_server would read it to the end, however slowly it came. Closing at once has its own cost. lwIP answers a close over unread bytes with a RST and drops what is still queued to send, so the client loses part of the refusal. A PIN sent during the lockout could get only 84 bytes of the `429`, and a `401` sent before the body was read was cut short in the same way.

So `refuse_with_policy()` in `firmware/components/slate_api/slate_api.c` sends the refusal first. If the declared `Content-Length` is at most 1024 bytes (`REFUSED_BODY_MAX`), it then reads and discards what is left for at most one second in total (`REFUSED_BODY_BUDGET_US`), and closes. A larger body is not waited for. 1024 bytes is above the body limit of every route except the dashboard document and the firmware image. What a client sees is in [API.md](../API.md#refusing-a-request-that-has-a-body). Measured on a panel over Wi-Fi: esp_http_server parses in 128-byte blocks, so the body is left unread only when it runs past the block that ends the headers. Of 128 requests with a 14-byte PIN body, one for each position in a block, 13 lost the end of the `429` before this change and none after it.

**Rejected:** closing at once whatever the size, because the client then sees a dropped connection instead of the reason. **Rejected:** reading a body of any size within the same second, because a firmware image does not arrive in a second, so every refused upload would hold the HTTP task that long and still be cut off. A refused dashboard document above 1024 bytes can therefore still be cut short. **Rejected:** limiting each read instead of the whole body, because a client that sends a byte at a time never reaches such a limit. **Rejected:** reading the body before answering, because a client that never finishes it would wait out the second for an answer that was ready. **Rejected:** reading the PIN in the session handler only, because every route behind the shared credential check refuses the same way.

## A body is read within one time limit for the whole of it

Status: decided (#223)

esp_http_server's `recv_wait_timeout`, 5 s, bounds each read, not a body. The panel answers HTTP from one task, so a client that sent a byte every few seconds held every other request until its declared length had arrived: by calculation, about four minutes for a 63-byte `POST /session` body with a PIN set and over half an hour for a 511-byte `POST /wifi` form on the setup AP, and both routes answer anyone who can connect. In esp32sim, with a byte every 0.8 s, `GET /info` on a second connection was still unanswered 6.6 s after either head, and 31 s after the head of a `PUT /config` trickled at a byte every 4 s.

So every endpoint that reads its own body does it through `slate_api_recv_body()` in `firmware/components/slate_api/slate_api.c`. Before each read it sets `SO_RCVTIMEO` to what is left of one deadline, and afterwards it restores the timeout it found, because the connection may serve another request or pass to an asynchronous handler (`POST /ha`, `POST /tuya`). The firmware upload keeps its own deadlines in `receive_some()`. The deadline depends on the declared length, split at `REFUSED_BODY_MAX` (1024 bytes), above which only the dashboard document is accepted. What a client sees is in [API.md](../API.md#refusing-a-request-that-has-a-body).

- **Up to 1024 bytes, 5 s (`SMALL_BODY_BUDGET_US`).** Such a body fits in one TCP segment (lwIP's MSS is 1440 bytes), so a client normally delivers it at once, and the limit matters only when a segment is lost: 5 s covers the same segment sent three times at RFC 6298's minimum retransmission timeout of one second (1 + 2 s). It is also what the server gave one read before, so a small body that arrived after a single pause of up to 5 s is still accepted. The refusal then discards the rest for up to one second, as [the decision above](#a-small-refused-body-is-read-before-the-connection-closes) has it, so a trickling client holds the task for 6 s after its first body byte.
- **Above 1024 bytes, 30 s (`LARGE_BODY_BUDGET_US`).** The dashboard document is up to 64 KB (`SLATE_CONFIG_MAX_BYTES`) and needs a session, so only an administrator can hold the task this long. lwIP's default receive window is 5760 bytes, so 64 KB takes at least 12 round trips; at 500 ms each on a weak link, with one lost segment per window costing a one-second retransmission, that is about 18 s. 30 s leaves room over that estimate and equals the time the firmware upload allows without data. TODO(mateuszsikora): time a 64 KB `PUT /config` over a weak link on a panel. The editor itself gives up on `PUT /config` after 5 s for the whole request (`DEFAULT_TIMEOUT_MS` in `editor/src/lib/api.ts`), so a slow save from the browser fails there first.

**Rejected:** a shorter limit for each read, because a client that sends a byte within each one still never reaches it. **Rejected:** one limit for every body, because 5 s would refuse a dashboard on a weak link and 30 s would let anyone who can reach the panel hold it for 31 s with a PIN body. **Rejected:** a limit that grows with the declared length, because a slow client declares the largest body its route accepts and gets the longest wait anyway, and the routes have two sizes, not a range. **Rejected:** 1 s for a small body, like the discard after a refusal, because a body that needs one retransmission would be refused, while the longest hold would only fall from 11 s to 7 s: esp_http_server already waits 5 s for the first body byte before any endpoint runs. **Rejected:** closing without the discard second once a body runs out of time, because a client that is merely slow would get a reset instead of the reason. **Rejected:** keeping a loop in each component that reads a body, because restoring the receive timeout is the step a copy leaves out, and each limit should change in one place.

## Components are added one at a time, as real dashboards demand them

Status: postponed (#42)

Thermostat, media player, weather, energy, presence and alarm components are not built. Each is added when a real dashboard needs it, because a component designed without one is designed on speculation (ADR-2 makes the set curated on purpose).

## A remote preview is a snapshot of the screen, and waits

Status: postponed (#42)

When it comes: `lv_snapshot_take()`, downscaled to 400×240 RGB565 (~190 KB), sent over WebSocket and drawn into a `<canvas>`.

**Rejected:** a second renderer or a WASM build for the preview, for the reasons in [ADR-5](#adr-5-the-screen-is-the-preview).

## Historical charts are postponed

Status: postponed (#42)

When they come, the data is Home Assistant's `history/history_during_period`.

## The schema migrator is written with schema 2

Status: postponed (#42)

The version-check contract exists from schema 1 ([`DESIGN.md` §3.4](../DESIGN.md#34-migration)); the upgrade code is written when schema 2 is, because until then there is nothing to upgrade from.

## A HACS integration is a layer over the device API, and waits

Status: postponed (#42)

A HACS integration would be a convenience layer over the same device API ([ADR-4](#adr-4-the-device-api-is-a-public-contract)), available on every Home Assistant installation.

**Rejected:** a Home Assistant add-on in its place, because an add-on requires Home Assistant OS or Supervised.

## Icons and fonts stay built in until the set stops sufficing

Status: postponed (#42)

An asset manager, with icons and fonts fetched over HTTP, comes once the built-in set stops sufficing ([ADR-6](#adr-6-assets-are-compiled-into-the-firmware)). The 3.75 MB of LittleFS in the partition table leaves room for it ([`DESIGN.md` §6.3](../DESIGN.md#63-partition-table)).

## One board until someone brings another

Status: postponed (#42)

Slate supports the Waveshare ESP32-S3-Touch-LCD-7. Each further board has different pins, panel and touch controller, so one is added only if someone brings the board and is willing to test it ([`DESIGN.md` §0](../DESIGN.md#scope)).
