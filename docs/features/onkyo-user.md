# Onkyo and Integra receivers

The panel can control an Onkyo or Integra AV receiver by itself, over your local network: power, volume, mute and the input. It keeps a connection open to the receiver, so a change made with the remote or the volume knob shows on the panel straight away. You tell it about a receiver by putting the receiver's address in a tile's binding; publishing the dashboard is the whole setup. The panel controls the receiver's main zone only.

## Prepare the receiver

1. Connect the receiver to the same network as the panel, by cable or Wi-Fi.
2. Give it an address that does not change: a DHCP reservation on your router, or its mDNS name if it has one. The address is stored in the dashboard, so a lease that moves breaks every tile bound to that receiver until you fix the address.
3. `TODO(maintainer): which receiver setting (network standby, network control) must be on for the panel to reach the receiver while it is in standby.`

There is no password to enter: receivers accept network control from anyone on the network, as their remote control does.

## Add a receiver tile

1. In the editor, add a component from **Components**: **Light** for the receiver itself, **Sensor** for the input or volume readout, **Scene** for input buttons or mute.
2. In the **Inspector**, set **Provider** to `Onkyo`. The list shows the provider with its current status, for example `Onkyo — unconfigured` on a panel whose dashboard has no receiver tile yet.
3. In **Resource ID**, type `<address>/<what>`, for example `192.168.1.60/main`. The parts are below; the exact format is in [Which Onkyo roles can be bound](../CONFIGURATION.md#which-onkyo-roles-can-be-bound).
4. For the receiver tile, set **Icon override** to `volume-high`, or the tile shows a light bulb.
5. Click **Publish changes**.

There is no Onkyo section in **Integrations** and nothing to connect there. Before the first receiver tile is published, the area under **Resource ID** says `No Onkyo resource on the published dashboard is in use yet. Type its ID above and publish the dashboard. If you already have, check the ID: the panel ignores one it cannot read.`; do that. If it still says so after publishing, the panel could not read any of the Onkyo IDs on the dashboard: check each against [What to bind](#what-to-bind) and [Input codes](#input-codes). Once the receiver has answered, the same area lists the receiver resources already on the published dashboard, by name, so another tile bound to one of them can be picked from the list. Resources not yet on the dashboard are not listed; type their IDs.

### What to bind

| `<what>` | Tile | Name on the panel | Does |
|---|---|---|---|
| `main` | Light, 1×1 | `Receiver` | shows power; tap to turn the receiver on or off |
| `main` | Light, 2×1 | `Receiver` | shows the volume with a slider; drag to set it, tap the icon to turn the receiver on or off |
| `input` | Sensor | `Source` | shows the selected input by name |
| `volume` | Sensor | `Volume` | shows the volume number, or `Muted` while mute is on |
| `input:<code>` | Scene | the input's name | selects that input |
| `mute` | Scene | `Mute` | turns mute on or off |

One 2×1 `main` tile gives both power and volume. The 2×2 size shows the same slider captioned `BRIGHTNESS`, so use 2×1 for volume. A 1×1 `main` tile is power alone.

A **Label override** replaces the name in the table. A Scene tile of 4×1 holds two to five buttons, which makes an input selector; each button shows its input's name.

### Input codes

`<code>` is the receiver's own two-character input code, the same one its manual lists for network control. Upper or lower case both work. The panel names these codes; any other valid code still works and is shown as the code itself.

| Code | Name | Code | Name | Code | Name |
|---|---|---|---|---|---|
| `00` | `VCR/DVR` | `12` | `TV` | `26` | `Tuner` |
| `01` | `CBL/SAT` | `20` | `TV/Tape` | `29` | `USB` |
| `02` | `Game` | `22` | `Phono` | `2b` | `Net` |
| `03` | `Aux` | `23` | `CD` | `2e` | `Bluetooth` |
| `05` | `PC` | `24` | `FM` | `33` | `DAB` |
| `10` | `BD/DVD` | `25` | `AM` | | |

## Control the receiver

- **Power.** Tap the 1×1 `main` tile, or the icon of the 2×1 one. The tile pulses until the receiver confirms, normally within a fraction of a second.
- **Volume.** Drag the 2×1 slider and let go. The slider position is sent as the receiver's own volume number, so 40% asks for volume 40. There is no ceiling of its own: the top of the slider asks for volume 100 or the loudest the receiver allows, whichever is lower. Setting a volume above 0 while the receiver is in standby turns it on first. Moving the slider to 0 does not turn it off. When the receiver's volume is above 100 the slider shows 100%.
- **Input.** Tap an input button. A receiver in standby is turned on first.
- **Mute.** Tap the `Mute` button. A scene button only flashes when tapped and keeps no state, so bind a `volume` Sensor beside it: it reads `Muted` while mute is on.

Anything done on the receiver itself, with its remote, its knob or another app, shows on the panel as soon as the receiver reports it. If the receiver does not confirm a change within 3 seconds, or the panel cannot send it, the tile goes back to what it showed before and gets a warning-coloured outline for a moment.

While the editor's **Preview** is on, taps on the panel do not reach any device.

## What the panel shows

| Situation | Tiles | Panel bar | Editor |
|---|---|---|---|
| Every receiver connected and answering | current state | `PROVIDERS ONLINE` | `Onkyo` with status `online` |
| Some receivers connected, or a receiver accepts the connection but never answers | tiles of the others dimmed; a receiver that never answered keeps the placeholder | `ONKYO DEGRADED` | `degraded` |
| No receiver connected now, but one answered earlier | every receiver tile dimmed | `ONKYO OFFLINE` | `offline` |
| The panel tried every receiver, none is connected, and none has ever answered | every receiver tile shows the placeholder | `ONKYO ERROR` | `error` |
| Just published, not every receiver tried yet | placeholder | `ONKYO CONNECTING` | `connecting` |
| The panel lost Wi-Fi | every receiver tile dimmed | `ONKYO OFFLINE` | `offline` |

The panel bar text is the connection status in the panel's default top bar; with several providers in trouble it lists them joined by ` + `. A `badge` bar item for this provider shows `Onkyo` with a coloured dot instead.

**A placeholder** reads `onkyo:` followed by the resource ID, for example `onkyo:192.168.1.60/main`. It means the receiver has not answered yet since the tile was published, or the resource ID does not follow the format and is ignored. Check the address, then the spelling: `input:` takes exactly two characters, each `0` to `9` or `a` to `f`.

**A dimmed tile** belongs to a receiver whose connection dropped. It keeps its last state, shows `-` in place of the value or the icon, and does not respond to taps. The panel keeps trying to reconnect, first after 2 seconds and then less often, down to once every 30 seconds; when the receiver answers, the tiles come back on their own.

## See also

- [onkyo-technical.md](onkyo-technical.md): how the provider works.
- [Which Onkyo roles can be bound](../CONFIGURATION.md#which-onkyo-roles-can-be-bound): the resource ID format.
- [dashboard-user.md](dashboard-user.md) and [editor-user.md](editor-user.md): building and publishing a dashboard.
- [providers-user.md](providers-user.md): what providers are and how their status is shown.
