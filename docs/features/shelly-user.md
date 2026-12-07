# Shelly

The panel can switch Shelly relays and show their readings by itself, over your local network, with nothing else running: no Home Assistant, no script, no cloud account. You tell it about a device by putting the device's address in a tile's binding; publishing the dashboard is the whole setup. Both Shelly generations work, first-generation devices such as the Shelly 1 and second-generation ones such as the Plus 2PM, and the panel works out which one it is talking to.

## Prepare the device

1. Connect the Shelly to the same network as the panel.
2. Leave its login protection off. The panel has no way to send a Shelly password, and a protected device is one it cannot read.
3. Give it an address that does not change: a DHCP reservation on your router, or use its mDNS name (for example `shelly1-abcdef123456.local`) instead of its IP address. The address is stored in the dashboard, so a lease that moves breaks every tile bound to that device until you fix the address.

## Add a Shelly tile

1. In the editor, add a component from **Components**: **Light** for the relay, **Sensor** for a reading.
2. In the **Inspector**, set **Provider** to `Shelly`. The list shows the provider with its current status, for example `Shelly — unconfigured` on a panel whose dashboard has no Shelly tile yet.
3. In **Resource ID**, type `<address>/<what>:<channel>`, for example `192.168.1.51/switch:0`. The parts are below; the exact format is in [Which Shelly devices can be bound](../CONFIGURATION.md#which-shelly-devices-can-be-bound).
4. Fill in **Label override**. A Shelly does not report a name, so without a label the tile shows the resource ID itself, such as `192.168.1.51/switch:0`.
5. Optionally fill in **Icon override**. A relay tile shows a light bulb unless you set one.
6. Click **Publish changes**.

There is no Shelly section in **Integrations** and nothing to connect there. Before the first Shelly tile is published, the area under **Resource ID** says `No Shelly resource on the published dashboard is in use yet. Type its ID above and publish the dashboard. If you already have, check the ID: the panel ignores one it cannot read.`; do that. If it still says so after publishing, the panel could not read any of the Shelly IDs on the dashboard: check each against [What to bind](#what-to-bind), for example a channel of one digit, `switch:0` and not `switch:00`. Once a Shelly tile is published, the same area lists the Shelly resources on the published dashboard that the panel has read, so another tile bound to one of them can be picked from the list. Resources not on the dashboard, or not read yet, do not appear; type their IDs. The list may say `No supported Shelly resources were found.` or `No matching light resources. You can still type an ID above.`

### What to bind

`<channel>` is the relay's channel number, one digit: a single relay has only `0`; the two sides of a Plus 2PM are `0` and `1`.

| `<what>` | Tile | Shows | Works on |
|---|---|---|---|
| `switch` | Light, 1×1 | the relay, on or off; tap to switch it | both generations |
| `power` | Sensor | the power the channel draws now, in W | both generations, on devices that measure power |
| `voltage` | Sensor | mains voltage, in V | second generation only |
| `temperature` | Sensor | the channel's temperature, in °C | second generation only |

Bind a relay to a **1×1** Light tile, which switches the relay when tapped anywhere. A 2×1 or 2×2 tile works too, but only its icon switches the relay, and the rest of it stays empty: it has no slider, because a relay has no brightness.

One device can feed many tiles: `192.168.1.51/switch:0` on one tile and `192.168.1.51/power:0` on the one beside it are read together.

## Switch a relay

Tap the 1×1 tile, or the icon of a larger one. The tile changes at once and pulses while the panel waits for the relay; the panel then reads the relay back and the pulse stops. If the relay does not confirm within 3 seconds, or cannot be reached, the tile goes back to the state it showed before and gets a warning-coloured outline for a moment.

Switching the relay any other way, with its own button, a wall switch or the Shelly app, shows on the panel within about 5 seconds, a little longer while other Shelly devices on the dashboard are not answering. Readings refresh at the same pace.

While the editor's **Preview** is on, taps on the panel do not reach any device.

## What the panel shows

| Situation | Tile | Panel bar | Editor |
|---|---|---|---|
| Every Shelly device answers | the current state or reading | `PROVIDERS ONLINE` | `Shelly` with status `online` |
| Just published, the panel has not asked every device yet | the last known value, dimmed, or the placeholder below | `SHELLY CONNECTING` | `connecting` |
| Some devices answer and some do not | tiles of the silent devices dimmed, the rest normal | `SHELLY DEGRADED` | `degraded` |
| No device answers now, but some did earlier | every Shelly tile dimmed | `SHELLY OFFLINE` | `offline` |
| No device has ever answered | every Shelly tile shows the placeholder | `SHELLY ERROR` | `error` |
| The panel lost Wi-Fi | every Shelly tile dimmed | `SHELLY OFFLINE` | `offline` |

The panel bar text is the connection status in the panel's default top bar; with several providers in trouble it lists them joined by ` + `. A `badge` bar item for Shelly shows `Shelly` with a coloured dot instead.

**A dimmed tile** belongs to a device that answered before and has stopped. It keeps its last state, shows `-` in place of the value or the icon, and does not respond to taps until the device answers again. Other Shelly devices are not affected.

**A placeholder** reads `shelly:` followed by the resource ID, for example `shelly:192.168.1.51/switch:0`. It means the panel has never had a value for this tile. Check, in order:

- the address: a typo, a moved DHCP lease, or a device on another network all look the same, `SHELLY ERROR` when no Shelly device has ever answered;
- the `<what>` part: `voltage` and `temperature` never produce a value on a first-generation device, and `power` never does on a device that does not measure power;
- the channel: `switch:1` on a single-relay device never produces a value;
- the spelling: a resource ID that does not follow the format is ignored by the panel and stays a placeholder.

A placeholder is different from a dimmed tile with `-`: the `-` means the value existed and was lost, the placeholder means there never was one.

## See also

- [shelly-technical.md](shelly-technical.md): how the provider works.
- [Which Shelly devices can be bound](../CONFIGURATION.md#which-shelly-devices-can-be-bound): the resource ID format.
- [dashboard-user.md](dashboard-user.md) and [editor-user.md](editor-user.md): building and publishing a dashboard.
- [providers-user.md](providers-user.md): what providers are and how their status is shown.
