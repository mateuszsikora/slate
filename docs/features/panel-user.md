# Panel

The panel is the Waveshare ESP32-S3-Touch-LCD-7 that Slate runs on: a 7" 800×480 touchscreen. This document covers what it does on its own, whatever dashboard it shows: how it starts, what it shows while it does, how it keeps time and which time zone it uses, how the touchscreen and the backlight behave, and the ten-second hold that erases it.

## Power the panel

1. Use a supply and a cable that can deliver what [What you need](../../README.md#what-you-need) asks for. A thin cable on a long run dims or browns out the backlight before anything reports an error.
2. Plug it in. There is no power switch: the panel starts as soon as it has power, and every restart, including one after an update or a factory reset, goes through the same start.

The panel is meant to stay powered. Nothing needs to be shut down before you unplug it, but a dashboard you published is already saved, and a change still in the editor's draft is not on the panel at all.

## What the screen shows while it starts

1. **Dark glass.** The backlight stays off until the panel has drawn a complete first picture, so the screen never shows leftover noise.
2. **The test pattern**, lit at the brightness the panel was last running at (see [brightness-user.md](brightness-user.md)); a panel with nothing remembered lights at full brightness. It has coloured and grey bars across the top, a grid with a centre cross, four squares in the corners, a tile reading `BACKLIGHT OFF`, a bar sliding left and right along the bottom edge, and two lines of text:
   - `SLATE DISPLAY  |  800x480 RGB565  |  2FB + VSYNC + BOUNCE`
   - `TOUCH  waiting  |  corners 0/4  |  backlight on`
3. **What the panel is for**, normally a moment later: your dashboard, the message a panel without a dashboard shows ([dashboard-user.md](dashboard-user.md)), or, when the panel cannot reach a network, the setup card ([setup-user.md](setup-user.md)).

A clock in the system bar reads `--:--` until the panel has fetched the time, which it can only do once it is on your network (see the next section).

### Using the test pattern

While the test pattern is on screen it answers to touch, which makes it a quick check of a new or repaired touchscreen. Normally it is replaced a moment after the panel starts, so there is time for this only when it stays (see [When something is wrong](#when-something-is-wrong)):

- Wherever you touch, a small cross follows your finger and stays where you lift it, and the text line shows the coordinates: `TOUCH  <x>,<y>  |  presses <n>  |  corners <c>/4  |  backlight on`.
- Each corner square changes colour the first time you touch it. A corner that lights for the wrong touch, or never lights, means the touch layer and the display disagree.
- Tapping `BACKLIGHT OFF` turns the backlight off. The brightness schedule turns it back on within about a second, sooner if you touch the dark screen; the touch itself does not reach the pattern. A 5-second safety timer in the pattern would do the same if the schedule did not.

## Choose the time zone

The panel keeps one time zone for its clock and its night schedule. It is part of the dashboard, so it is set in the editor and published with the rest of it.

1. Open the editor and select **Settings** in the top bar. The button is unavailable until the editor has loaded the panel's dashboard.
2. In the **Panel behavior** dialog, pick a zone in **Time zone**.
3. Close the dialog and select **Publish changes**. Until you do, the change is only in the editor's draft, as the dialog says: `Changes stay in the draft until you publish them.`

The choices:

| Choice | What it means |
|---|---|
| `UTC — firmware default` | the default. Removes the time zone from the dashboard, and the panel uses UTC |
| an IANA zone name, such as `Europe/Warsaw` or `America/New_York` | that zone, including its daylight-saving changes, which the panel applies by itself |
| `Unsupported by this firmware: <name>` | shown only when the dashboard already names a zone this firmware does not know, for example in an imported dashboard. Pick a zone from the list to replace it |

The list is the 599 names the panel's firmware carries, including older aliases such as `US/Pacific` and plain `UTC`. A name the panel does not know is not an error: the dashboard is still accepted, and the panel keeps the zone it was already using, which after a restart is UTC.

## How the panel keeps time

The panel has no clock that survives a power cut. It asks for the time over the network every time it joins your Wi-Fi network, including after a router outage:

- It asks your router first, when the router offers a time server.
- Otherwise it asks `pool.ntp.org`, which needs a route to the internet.

Until an answer arrives, the panel does not know the time. The system bar's clock shows `--:--`, and the night schedule does not dim the screen (see [brightness-user.md](brightness-user.md)). A panel in network setup mode has no network to ask, so it stays in that state until it joins one.

## Use the touchscreen

- Tap a tile to operate it. The screen reads one finger at a time.
- The touchscreen needs no calibration and has none to adjust.
- On a screen that has gone dark, the first touch wakes it instead of operating the tile under your finger, when the dashboard is set up that way. That behaviour belongs to the brightness settings: [brightness-user.md](brightness-user.md).

## The backlight: on and off, or dimmable

How bright the panel can be depends on the board:

- **A board as it ships** can only switch its backlight fully on or fully off. Every brightness above 0 % is full brightness; only 0 % is dark.
- **A board with the backlight modification**, a wire soldered from a testpad to a free pin and a firmware built for it, dims to the percentage asked for. The modification and the build are in [backlight-dimming.md](../guides/backlight-dimming.md). A release update installs a firmware built without it, which turns a modified board back into an on-and-off one.

When the screen is on, at what level, and when it goes dark is the brightness schedule's: [brightness-user.md](brightness-user.md). Three screens override it and keep the backlight fully on: the setup card and the `NETWORK OFFLINE` banner, because their address has to stay readable, and the factory reset card.

## Hold the screen for 10 seconds: factory reset

**Holding one finger anywhere on the screen for 10 seconds without lifting it erases the panel.** There is no confirmation: when the 10 seconds are up, the erase has started. If you lift your finger before then, nothing is erased.

1. Back up your dashboard first if you want it again: **Export JSON** in the editor's **Import or export JSON** section saves it to a file ([editor-user.md](editor-user.md)).
2. Hold one finger on the screen and keep it there.
3. After 10 seconds the screen shows, at full brightness:

   ```
   FACTORY RESET
   Erasing the dashboard, credentials and security settings.
   The panel will restart in network setup mode.
   ```

4. The panel restarts within a second of the erase, with no dashboard, no Wi-Fi network, no administrator security settings, no External API keys and no Home Assistant or Tuya credentials, and raises its setup access point ([setup-user.md](setup-user.md)).

The tile under your finger is not operated by the hold. It works on any screen, including the setup card, which reminds you of it: `Recovery: hold anywhere on the screen for 10 seconds to erase all settings.` While the panel is writing a firmware update, the hold may not count: the panel then reads the touchscreen too rarely to tell a held finger from separate taps, and starts the ten seconds again after each gap. The editor's factory reset does the same erase after asking first ([editor-user.md](editor-user.md)).

## Tell two panels apart

**Identify panel** in the editor's device panel makes the screen flash in the default theme's accent colour three times, for about a second, over whatever it is showing. The dashboard is not changed. If the panel cannot flash, the editor says `The panel could not start the identify flash.`

## When something is wrong

| What you see | What it means |
|---|---|
| The screen stays dark, but the panel answers in the browser at its address | the display did not start. The panel runs on without a screen so that it can still be reached and updated over the network ([updates-user.md](updates-user.md)). Restart it; if that does not help, the panel's log says why ([panel-technical.md](panel-technical.md#failure-modes) lists the lines) |
| The test pattern stays on screen and the dashboard never replaces it | the panel's dashboard runtime did not start. The rest of the panel works; restart it |
| Touching does nothing, everywhere, from the moment it starts | the touch controller did not answer when the panel started. The display, the network and the editor still work. Restart the panel by unplugging it |
| The clock shows `--:--` | the panel has not fetched the time yet: it is not on a network, it is in setup mode, or neither your router nor `pool.ntp.org` answered |
| The clock is hours off | no time zone is set, so the panel shows UTC, or the dashboard names a zone this firmware does not know. The editor shows the second case as `Unsupported by this firmware: <name>` |
| A brightness between 1 % and 99 % looks the same as 100 % | the board is unmodified and can only switch its backlight on and off. See [The backlight: on and off, or dimmable](#the-backlight-on-and-off-or-dimmable) |

## See also

- [brightness-user.md](brightness-user.md): the day and night brightness, the screen-off timer and waking on touch.
- [setup-user.md](setup-user.md): the setup card, the access point and joining a network.
- [dashboard-user.md](dashboard-user.md): what the screen shows once the panel has started, including the system bar and its clock.
- [backlight-dimming.md](../guides/backlight-dimming.md): the board modification that lets the backlight dim.
- [panel-technical.md](panel-technical.md): how all of this works, for whoever changes it.
