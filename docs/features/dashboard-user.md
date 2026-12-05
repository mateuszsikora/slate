# Dashboard

The dashboard is what the panel shows once it is set up: a bar across the top and, below it, pages of tiles that show and control your lights, covers, sensors and scenes. You design it in the editor and publish it to the panel; this document is about using it on the panel itself. What a dashboard document may contain is in [`CONFIGURATION.md`](../CONFIGURATION.md), and building one in the browser is in [the editor's user document](editor-user.md).

## Read the screen

The 800×480 screen has two parts.

- **The system bar**, the top strip. It is information only: touching it does nothing.
- **The page**, below the bar: a grid of four columns and three rows of tiles. A tile takes one cell or several; which sizes exist is in [the grid](../CONFIGURATION.md#the-grid).

What the bar shows depends on whether your dashboard lays it out.

- **A dashboard with no bar layout** gets the default bar: the time on the left; the page title in the middle (the page id if the page has no title), with the page number such as `2 / 3` under it when there is more than one page; and the connection status on the right.
- **A dashboard with a bar layout** shows exactly the items it places, and nothing else: clock, page title, page number, a provider badge with a coloured dot, or the reading of one light, cover or sensor. The items and their colours are described in [the system bar](../CONFIGURATION.md#the-system-bar). A page number item stays empty on a one-page dashboard, and a bar laid out as empty stays blank.

The clock reads `--:--` until the panel knows the time.

The connection status of the default bar is one line:

- `PROVIDERS ONLINE` in the accent colour while every integration your dashboard uses is working.
- The name and state of each integration that is not working, in capitals, for example `HA OFFLINE + DIRECT CONNECTING`. The states are `ERROR`, `OFFLINE`, `CONNECTING` and `UNCONFIGURED`, the most serious first, and a long line ends in `...`. The line is in the warning colour when one of them is connecting, offline or in error, and in a muted colour when the worst is `UNCONFIGURED`.
- `HA DEGRADED` and the like, in a muted colour, when every integration works but some with reduced service.

Only integrations that at least one tile uses are listed.

## Move between pages

Swipe left across the page to go to the next page, and right to go back. The pages do not wrap around: a swipe past the last or the first page does nothing. A swipe that starts on a slider moves the slider instead; a swipe that starts on any other part of a tile, buttons included, turns the page. The page number in the bar follows.

The panel starts on the dashboard's home page after a restart.

## Use the tiles

Each tile shows one device, called a resource, from one of your integrations. Its name is the tile's label if the dashboard gives one, otherwise the name the integration reports, otherwise the resource id. A name too long for the tile ends in `...`. A tile shows only the controls the device supports: a lamp that cannot dim has no brightness slider.

| Tile | What it shows | What touch does |
|---|---|---|
| Light, 1×1 or 1×2 | bulb icon, name, a dot that is lit while the light is on | tap to switch on or off |
| Light, 2×1 or 4×1 | icon, name, brightness in per cent, slider | drag the slider and let go to set the brightness; tapping the tile does nothing |
| Light, 2×2 | large icon, name, `BRIGHTNESS` and `COLOUR TEMPERATURE` sliders with their values (`62%`, `2700 K`) | drag a slider and let go; tapping the tile does nothing |
| Cover, 1×1 | an icon that shows closed, part open or open, name, position | tap to open or close |
| Cover, 1×2 or 2×1 | icon, name, position in per cent, up, stop and down buttons | up opens, down closes, stop is available only while the cover moves |
| Sensor | the reading, large, with its unit and name; 2×1 and wider add an icon for the kind of reading | nothing; sensors are read-only |
| Scene, 1×1 | icon and name | tap to activate |
| Scene bar, 4×1 | two to five scene buttons side by side | tap a button to activate that scene |

A slider sends its value once, when you lift your finger; while you drag, the number beside it follows. While a cover moves, an arrow beside its position pulses in the direction of travel.

A long sensor reading is drawn in a smaller type so that it fits, rather than being cut off.

A tile whose type this firmware does not know, typically from a dashboard written for a newer firmware, shows `Unknown component` and the type name in the warning colour, and does nothing.

## While an action is pending

When you touch a control, the tile shows the result straight away and outlines itself in the accent colour until the device confirms. On a light the outline pulses. Its controls do not respond until then.

- **Confirmed:** the outline disappears and the tile keeps the new state.
- **Failed, or no confirmation within about three seconds:** the tile returns to the device's real state and is outlined in the warning colour for about a second and a half.
- **A scene** cannot report a state, so an accepted activation instead fills the scene's button with the accent colour for half a second.

## When a device or integration is not available

| What you see | Why |
|---|---|
| The tile at half brightness, with `-` in place of the value, the icon or the position, and its controls disabled | the device reports itself unavailable, or its integration is offline. A sensor shows `-` and keeps its unit; a light or a cover keeps its name |
| The tile shows `provider:resource`, for example `ha:light.kitchen`, in the warning colour | the panel has never heard of this resource: the integration has not reported it yet, or it no longer exists. The text is what to look for in the editor |
| The same text with a warning outline | the dashboard names an integration this firmware does not have |
| `provider:resource` and a second line such as `Expected light, got sensor`, with a warning outline | the device exists but is a different kind of thing than the tile expects |
| A bar reading shows `-`; on a light or cover item the dot turns the warning colour | the same causes, for a bar item |

When the device or integration comes back, the tile returns to normal on its own.

## Edit mode

The editor puts the panel into edit mode while you arrange a dashboard; see [the editor's user document](editor-user.md).

- Touching a tile sends nothing to your devices. A slider you drag moves, and returns to the device's real value within about a second.
- Swiping between pages still works.
- With the default bar, the connection status reads `EDIT MODE` in the warning colour. A dashboard with its own bar layout shows no marker.
- Changes you make in the editor appear on the panel as you make them, without being saved on it.

When edit mode ends, because the editor leaves it or stops answering (the timeout is in [the device API](../API.md#device-controls)), the panel puts the saved dashboard back and only then lets tiles act again.

## When a new dashboard arrives

When the editor publishes a dashboard, the screen is rebuilt at once; there is no restart. You stay on the page you were on if the new dashboard still has a page with the same id, otherwise you land on its home page. The theme, the time zone of the clock and the brightness settings change at the same moment. A dashboard that sets no time zone shows the clock in UTC.

A dashboard the panel refuses changes nothing on the screen: the previous dashboard stays, with all its tiles working. The editor shows why; what each reason means is in [validation errors](../CONFIGURATION.md#validation-errors).

If the panel showed the new dashboard but could not save it, it keeps showing it until the editor's next edit session ends or the panel restarts, whichever comes first, and then returns to the last dashboard it saved. The editor reports the failure.

## Screens without a dashboard

Instead of a dashboard the panel shows a card with a heading and a sentence. The heading also appears in the middle of the bar.

| Heading | Sentence | When |
|---|---|---|
| `NO DASHBOARD` | `Open the editor, create a dashboard, and publish it to this panel.` | nothing has been published yet, or the panel was reset |
| `FIRMWARE UPDATE REQUIRED` | `Update Slate firmware, then reopen the editor.` | the saved dashboard was written for a newer firmware |
| `CONFIGURATION ERROR` | `Open the editor to repair or replace the stored dashboard.` | the saved dashboard is not valid |
| `CONFIGURATION ERROR` | `The stored dashboard could not be read. The device API remains available.` | the saved dashboard could not be read from the panel's storage |
| `DASHBOARD ERROR` | `The dashboard could not be built. The device API remains available.` | the saved dashboard is valid but the panel could not draw it |

While the panel is connected to your network, the card also shows a QR code, `Open http://<address>` with the panel's address, and `Scan to open the editor`. The card updates on its own when the panel gets an address. Publishing a dashboard from the editor replaces the card.

## See also

- [`CONFIGURATION.md`](../CONFIGURATION.md): every field of the dashboard document.
- [Editor](editor-user.md): designing, previewing and publishing a dashboard.
- [Panel](panel-user.md): starting up, the clock, the backlight and touch.
- [Brightness](brightness-user.md): the day and night schedule and the screen turning off.
- [Providers](providers-user.md): the integrations behind the tiles.
- [Dashboard technical document](dashboard-technical.md).
