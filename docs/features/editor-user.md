# Editor

The editor is the web page a Slate panel serves to arrange its dashboard: which tiles sit where on each page, what each tile controls, what the system bar along the top of the screen shows, and which theme and time zone the panel uses. It runs in your browser and talks only to the panel; nothing is installed and there is no account. The panel's own screen is the preview: the editor draws plain rectangles, and the panel shows what they will look like.

## Open the editor

1. Find the panel's address. After setup the panel's screen shows it, with a QR code that opens it; [setup-user.md](setup-user.md) covers getting the panel onto your network.
2. Open `http://<address>/` in a browser on the same network. The panel also answers at its name, `http://slate-<mac6>.local/`, where `slate-<mac6>` is the name shown in the editor's top bar and on the unlock page.

While the page reaches the panel it shows `Reaching the panel…`. The editor is not served on the panel's setup access point; there, the same address opens the Wi-Fi setup page.

## Unlock the editor

If an administrator PIN was set during setup, the editor opens on `Open the editor`, with the panel's device name, model, firmware version and address.

1. Type the PIN (4 to 12 digits) into `Administrator PIN`.
2. Select `Open`.

Without a PIN the editor opens straight into the workspace. Every new page load asks for the PIN again: the browser does not remember it. With a PIN, `Lock` in the top bar ends the session and returns to the unlock page; with unpublished changes it first asks `Discard unpublished changes and lock the editor?`.

| Message | Meaning |
|---|---|
| `That PIN is not correct.` | The panel refused the PIN. |
| `Too many attempts. Wait 30 seconds and try again.` | Five wrong PINs; the panel refuses for 30 seconds. |
| `The session ended. Enter the administrator PIN again.` | The panel stopped accepting this session, for example after the PIN was changed. |

A forgotten PIN cannot be recovered; the unlock page says `Forgot the PIN? Hold the panel for 10 seconds to factory-reset it.` The gesture is described in [panel-user.md](panel-user.md).

## The workspace

- **Top bar**: the device name, one tab per page and `+ Page`, `Settings`, `Integrations`, the `Theme` list, a coloured dot per provider with its name, `Discard`, `Preview`, the publish button, the connection indicator and, with a PIN, `Lock`.
- **Page row**: the page's title, `Make home` and `Delete page`, and the preview status on the right.
- **System bar**: what the strip along the top of the panel shows.
- **Components**, **the grid** and **Inspector**, side by side.
- **Import or export JSON**, folded under the grid.
- **Sidebar**: `Device`, `Firmware updates` and `Log`.

A panel with no dashboard shows `Build your first page` and a `Create dashboard` button, which starts one page called `Home` with the first theme the panel carries.

## Add and arrange tiles

The grid is four columns by three rows, the same as the panel.

1. Drag a component from `Components` onto a grid cell, or select it to put it in the first free space. The editor selects the new tile and says `Tile added. Choose its provider and resource in the inspector.`
2. Drag a tile to move it, or focus it and use the arrow keys.
3. Drag the handle in a tile's corner to resize it; it snaps to the nearest size that component supports. With the handle focused, `Enter` cycles through the sizes.

| Component | Sizes |
|---|---|
| `Light` | 1×1, 2×1, 2×2 |
| `Cover` | 1×1, 1×2, 2×1 |
| `Sensor` | 1×1, 2×1, 2×2 |
| `Scene` | 1×1, and 4×1 for a bar of two to five scenes |

A tile shows its component, its label or resource (blank for a new tile, whose resource is empty until you choose one; `Choose a resource` only for a tile with no binding at all), its provider and resource (`not bound` when it has no binding) and its size. A move or resize that would overlap another tile or leave the grid is refused with `That size or position overlaps another tile or leaves the grid.`; a new tile with no room left gives `There is no <w>×<h> space left.`

## Set up a tile in the inspector

Select a tile; `Inspector` shows its id and these fields. With no tile selected it says `Select a tile to edit its resource and presentation.`

- **Component**: switch between light, cover, sensor and scene. The tile goes back to that component's default size. A component this editor does not know shows as `<type> (newer firmware)`.
- **Size**: the sizes the component supports.
- **Label override**: replaces the resource's name on the tile. Empty uses the resource name.
- **Icon override**: an icon name such as `lightbulb-outline`. Empty uses the resource's icon.
- **Provider**: where the resource comes from, listed as `<provider> — <status>`.
- **Resource ID**: type the id, or pick from the list below it. The list can be searched (`Search resources`) and filtered by area (`All areas`), and shows up to 80 matches, each with its area and id and `unavailable` when the resource is not answering. Tuya resources can only be picked from the list.
- **Scenes**: a 4×1 scene tile has a tab per scene (`Scene 1`, `Scene 2`, …), `+ Scene` up to five, and `Remove scene` while it has more than two.
- **Delete tile** removes it (`Tile removed from the draft.`).

What each provider offers, and how its resource ids look, is in that provider's document (see [Connect integrations](#connect-integrations)).

## Edit the system bar

The system bar is the strip along the top of the panel, twelve slots wide. A dashboard that has never customised it shows `The panel is using the compatible clock, title, status and page-number layout.`

1. Select `Customize bar`. The editor starts from a clock in slots 1–2, the page title in 3–8, the page number in 9 and a provider badge in 10–12.
2. For each item choose `Item`: `Clock`, `Page title`, `Page number`, `Provider badge` or `Resource`, then `Start slot` (1–12) and `Width` in slots. A badge needs a `Provider`; a resource needs a provider and a resource from the same picker the inspector uses, and `Shows` (`Sensor reading`, `Light` or `Cover`) follows the resource you pick. Badges and resources take a `Label override`.
3. `Add item` puts a clock in the first free space; `Remove` deletes an item. `Use compatible layout` goes back to the default bar, and a bar with every item removed stays blank on the panel (`This configuration intentionally leaves the system bar blank.`).

An item bound to a resource takes at least two slots, and a scene cannot be a bar item ([invariant 9](../invariants.md)). Problems are listed under the slot preview until they are fixed:

- `Item <n> must start in slots 1–12.`
- `Item <n> extends beyond the twelve-slot bar.`
- `Item <n> needs at least 2 slots to show a value and a name.`
- `Item <n> needs a provider.`
- `Item <n> needs a resource.`
- `Item <n> cannot be a scene: scenes have no state to show.`
- `Items <a> and <b> overlap at slot <s>.`

What each item shows on the panel is in [dashboard-user.md](dashboard-user.md).

## Manage pages

- `+ Page` adds a page called `Page <n>` and opens it.
- Select a tab to open that page. The home page's tab is marked and its tooltip says `Home page`.
- `Page` in the page row renames the page; empty falls back to its id.
- `Make home` makes this page the one the panel shows first.
- `Delete page` removes it. The last page cannot be deleted: the button is disabled and its tooltip reads `A dashboard must keep at least one page`.

## Preview on the panel

Changes start as a draft in the browser. To see them on the panel while you work:

1. Select `Preview`. It becomes `Previewing`, and the panel enters edit mode: it shows the draft and does not send actions to your devices.
2. Edit. About a third of a second after each change the panel shows it. Nothing is written to the panel's storage, and leaving preview drops it.
3. Select `Previewing` to leave preview.

`Preview` is disabled while the editor is not connected. The preview status in the page row says:

| Status | Meaning |
|---|---|
| `No unpublished changes` | The draft is what the panel has stored. |
| `Preview is paused. Enter preview mode to update the panel.` | There are changes and preview is off. |
| `Waiting to update the panel.` | Preview was just turned on. It shows for an instant before `Updating panel…`. |
| `Updating panel…` | A change is on its way. |
| `Live on panel` | The panel shows the draft. |
| `Connection lost; the draft remains in this browser.` | The connection dropped. It shows for an instant: preview is turned off, so the status then reads `Preview is paused. Enter preview mode to update the panel.` The draft is kept. |
| `The draft is not valid yet (<code>).` or `Tile <id> is not valid yet (<code>).` | The panel refused the draft; the code names the problem in [the configuration reference](../CONFIGURATION.md#validation-errors). |
| `Enter preview mode before sending live changes.` | The panel had left edit mode. |
| `The panel did not answer; the draft remains in this browser.` | The request did not reach the panel. |
| `The panel rejected the preview (<code>).` or `The panel could not apply the preview.` | Any other refusal. |

## Publish or discard

- `Publish changes` stores the draft on the panel, which shows it from then on, also after a restart. While it works the button reads `Publishing…`, then `Published`. It is disabled while the editor is not connected. If the panel refuses, the preview status shows the reason with the same messages as above.
- `Discard` asks `Discard all unpublished changes?`, then returns to what the panel has stored and turns preview off.
- Closing or reloading the tab with unpublished changes makes the browser ask first.

When somebody else publishes to the panel while you have no unpublished changes, the editor loads their version.

## Export and import a configuration

Open `Import or export JSON` under the grid. A configuration file is a backup across reflashes and a way to copy a layout to another panel.

- `Export JSON` downloads the current draft, unpublished changes included, as `<device-name>-config.json`, and says `Exported <file>.`
- `Import JSON` opens a file picker. The editor checks the file with the panel (`Validating <file>…`) without changing anything. A valid file shows `<file> is valid and ready to publish.`; select `Publish imported configuration` to store it on the panel. If there are unpublished changes, it first asks `Replace the unpublished visual-editor draft with this imported configuration?`. Success says `Published <file>. The configuration is stored on the panel.`

A refused file shows `Import failed. The running configuration was not changed.` with one line per problem:

- `The document exceeds the 64 KB configuration limit.`
- `The document must be valid UTF-8.`
- `Invalid JSON: <detail>`
- `The file could not be read.`
- `The document is empty.`
- `The panel could not parse the document as UTF-8 JSON.`
- `The panel did not answer. Try again when it is reachable.`
- `The configuration could not be checked.` or `The panel rejected the document (<code>).`
- one line per validation error, such as `The tile overlaps another tile. (tile_overlap) at <path>`, prefixed with `Tile <id>: ` for a tile's own errors, and `The configuration is invalid. (<code>)` for a code this editor has no sentence for. The codes are listed in [the configuration reference](../CONFIGURATION.md#validation-errors).

A failed publish shows `Publishing did not complete cleanly. Check the panel before retrying.` with `The panel did not answer. The request may have reached it; inspect the running configuration before retrying.`, `The panel activated the document in memory but could not persist it. A reboot restores the previous stored configuration.`, `The configuration could not be published.`, or one of the lines above.

## Change settings

`Settings` opens `Panel behavior`, which has one setting, `Time zone`. `UTC — firmware default` leaves it unset; the list holds exactly the zones the panel's firmware can apply. A zone this firmware does not know shows as `Unsupported by this firmware: <zone>`. Like any other change it stays in the draft until you publish it. What the time zone changes on the panel is in [panel-user.md](panel-user.md).

Other panel settings live elsewhere:

- the backlight schedule and screen-off timer: [brightness-user.md](brightness-user.md);
- Wi-Fi and the administrator PIN, set on the panel's setup page: [setup-user.md](setup-user.md);
- firmware updates, in the sidebar's `Firmware updates`: [updates-user.md](updates-user.md).

## Connect integrations

`Integrations` opens a dialog with a card per provider that needs setting up; each card shows the provider's current status.

- **Home Assistant**: find or type its URL and paste a long-lived access token, then `Test and connect`. See [home-assistant-user.md](home-assistant-user.md).
- **Tuya**: region, Access ID, Access Secret and app account UID, then `Test and connect`. See [tuya-user.md](tuya-user.md).
- **External API**: create up to four access keys for your own scripts. A new key is shown once; closing the dialog before copying it asks `This key is shown only once. Close without copying it?`. See [direct-user.md](direct-user.md).

Shelly and Onkyo have no card: type the resource ID, the device's address followed by what to control (for example `192.168.1.51/switch:0` or `192.168.1.60/main`), as the tile's resource. See [shelly-user.md](shelly-user.md) and [onkyo-user.md](onkyo-user.md). How providers report their status is in [providers-user.md](providers-user.md).

## Identify or reset the panel

`Device` in the sidebar shows the panel's address, network, signal, uptime, memory, resource count, last reset and firmware version.

- `Identify panel` flashes the panel's screen, to tell two panels apart. On failure: `The panel could not start the identify flash.`
- `Factory reset` asks `Factory reset this panel? This permanently erases the dashboard, Wi-Fi settings, administrator security settings, External API keys, Home Assistant credentials, and Tuya credentials.`, then erases the panel and restarts it; the editor then shows `The panel is not answering`. On failure: `Factory reset did not complete. The panel may still reboot.`

If the panel had to reset its storage while starting, `Device` says `Storage was reset during boot: the stored configuration and credentials are gone.`

## Read the log

`Log` in the sidebar shows the panel's log as it happens, starting with the lines it kept from before you connected, and keeps the last 400 lines. It follows new lines; scroll up to stop following and select `follow` to resume. Empty, it says `Nothing logged yet.`, or `Waiting for the panel…` while the editor is not connected.

## Connection

The dot at the right of the top bar is the connection; hover for its name: `Connecting`, `Connected`, `Offline` or `Session ended`. While offline the editor keeps retrying, waiting longer each time up to 30 seconds, and your draft stays in the browser.

## When the panel is unreachable

If the panel does not answer when the page opens, or stops answering while the session starts, the editor shows `The panel is not answering`. When the editor can try the panel's `<name>.local` address instead, it adds `Nothing answered at <address>. If its address changed, the panel still advertises itself as <name>.local and this page is trying that now. The address is also on the panel's own screen.` It cannot when it never reached the panel and so does not know its name, when the page is already open at that name, when you have unpublished changes, or when the editor runs from `npm run dev`; then it adds `Nothing answered at <address>. Check that the panel is on and connected to your network. Its address is on the panel's own screen.`; open the address shown on the panel's screen. `Try again` asks again.

If the panel stops answering after the editor has reached it, for example because its address changed, the workspace stays open with the connection `Offline`. About five seconds later the editor asks for the same panel at its `slate-<mac6>.local` name, and asks again every ten seconds for as long as the panel does not answer. When that panel answers there, the editor shows `Found it — moving over` and `The panel answered at <address>. Opening the editor there. It is a new address, so a panel with a PIN asks for it again.`, then opens the editor at that address, which asks for the PIN again if one is set. It does not move while you have unpublished changes.

## See also

- [dashboard-user.md](dashboard-user.md): what tiles, the system bar and themes look like on the panel.
- [providers-user.md](providers-user.md): providers and their statuses.
- [The configuration reference](../CONFIGURATION.md): the file the editor exports and imports.
- [editor-technical.md](editor-technical.md): how the editor works.
