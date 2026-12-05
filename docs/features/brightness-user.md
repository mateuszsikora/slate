# Brightness

The panel lights its screen at one level by day and another by night, and it can turn the screen off when nobody has touched it for a while. You set both in the `settings` of the dashboard configuration; the panel applies them on its own from then on, follows the local time of the configured time zone, and keeps the screen fully lit whenever it is showing its setup details.

## Set the day and night brightness

The editor has no brightness controls. Its **Settings** dialog sets only the time zone, and it leaves every other setting as it was. You change brightness by editing the configuration file:

1. In the editor's **Configuration file** section, click **Export JSON**. The browser saves `<panel name>-config.json`.
2. Open the file and add or change these keys inside `"settings"`:
   ```json
   "settings": {
     "timezone": "Europe/Warsaw",
     "brightness_day": 100,
     "brightness_night": 20,
     "night_start": "22:30",
     "night_end": "06:30"
   }
   ```
3. Click **Import JSON** and choose the file. The panel checks it first.
4. Click **Publish imported configuration**. The new levels apply at once.

You can also send the whole document with `PUT /api/v1/config`, as in [Pushing a configuration](../CONFIGURATION.md#pushing-a-configuration). What each key means is in [Settings](../CONFIGURATION.md#settings). How the panel reads them:

| Key | When it is left out | Rules |
|---|---|---|
| `brightness_day` | `100` | A whole number. Below `0` is used as `0`, above `100` as `100`. |
| `brightness_night` | `100` | The same rules as `brightness_day`. |
| `night_start`, `night_end` | no night window | Exactly two digits, a colon and two digits, from `00:00` to `23:59`. The night starts at `night_start` and ends at the minute before `night_end`, so `22:30` to `06:30` is dark from 22:30 to 06:29 and wraps past midnight. Both must be present, valid and different, or the night window is ignored. |
| `timezone` | UTC | Sets the clock the night window is read on. See [panel-user.md](panel-user.md). |

A value of the wrong type, such as `"80"` in quotes or `80.5`, counts as left out.

## Turn the screen off when nobody uses it

Add these keys to `"settings"` the same way:

| Key | When it is left out | Rules |
|---|---|---|
| `screen_off_after` | never | Minutes without a touch before the screen goes dark. `0` or a negative number means never. |
| `wake_on_touch` | `true` | `true`: the first touch on a screen this timer turned off lights it again. `false`: it stays off. |

Every touch on a lit screen restarts the timer, and so does publishing a configuration.

## Get levels between off and full

On a board as it ships, the panel can only switch its backlight on or off, so every level above `0` is full brightness and `0` is off. Making the levels in between work needs a wire soldered on the board and a firmware built for it: [Backlight dimming](../guides/backlight-dimming.md). On a modified board, `1` is the dimmest light the panel gives and `100` is full; nothing in the configuration changes.

## What the screen does

### By day and by night

Within a second of the time crossing `night_start` the panel changes to `brightness_night`, and within a second of `night_end` back to `brightness_day`. The night level applies only once the panel has the time from the network. Until then it is never night.

### When the panel starts

The screen first lights at the level the schedule last used before the restart, and stays there until the panel has the time from the network. On a panel that has never applied a level, or after a factory reset, that is 100 %. The panel falls back to `brightness_day` sooner if the configuration has no night window, and after two minutes if no time arrives, so a panel with no network does not stay on an old night level.

A level of `0` is never the starting level: with `brightness_night: 0`, a panel that restarts at night lights at the last level above `0`, then turns dark once it knows it is night.

### When the screen is dark

A touch on a dark screen never reaches a tile, so you cannot switch a light by accident in the dark.

| Why the screen is dark | What a touch does |
|---|---|
| `screen_off_after` ran out, `wake_on_touch` is `true` | Lights the screen at the current day or night level. The touch does nothing else. |
| `screen_off_after` ran out, `wake_on_touch` is `false` | Nothing. The screen stays dark until you publish a configuration, the panel enters setup mode, or it restarts. A touch while the schedule's level is `0` is the exception: it cancels the timer's blanking, so the screen lights when the schedule moves above `0`. |
| The current level is `0` (for example `brightness_night: 0` at night) | Nothing visible. The screen lights when the schedule moves to a level above `0`. |

### In setup mode and during a factory reset

While the panel shows its setup details, either the full setup screen or the banner it shows over the dashboard when it has lost the network, the screen is at full brightness and never turns off, whatever the settings say. The same holds for the factory reset screen. The screen-off timer starts again when these screens go away. See [setup-user.md](setup-user.md) and [panel-user.md](panel-user.md).

### What the log says

The editor's **Log** panel shows what the schedule did, in lines tagged `brightness`:

- `day target 80% -> backlight 100% (on/off)`: the level asked for and the level the backlight is at. On a board as it ships every level above `0` reads `100%`, which is not a fault. A modified board reads `(pwm)` and the two numbers agree.
- `configured day 80%, night 20%, schedule enabled, screen off 10 min, wake on touch yes`: a published configuration changed the settings.
- `night schedule ignored: expected distinct HH:MM start and end`: `night_start` or `night_end` is missing, malformed or equal to the other. The panel stays on `brightness_day`.
- `brightness_night 150 is above 100; using 100` and `brightness_day -5 is below 0; using 0`: a level was out of range and the panel used the nearest valid one.
- `backlight woken by touch`: a touch lit a screen the timer had turned off.

The first word of the target line is the reason: `day`, `night`, `boot` (the starting level before the time is known), `inactivity` (the screen-off timer) or `setup`.

## See also

- [Settings](../CONFIGURATION.md#settings): every setting in the configuration.
- [Backlight dimming](../guides/backlight-dimming.md): the board modification and the build for it.
- [panel-user.md](panel-user.md): the clock, the time zone and the display.
- [editor-user.md](editor-user.md): importing, exporting and publishing a configuration.
- [brightness-technical.md](brightness-technical.md): how the schedule works.
