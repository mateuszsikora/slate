# Home Assistant

Connect a Slate panel to your Home Assistant instance and its tiles show your lights, covers, sensors, contacts and scenes, and control them. The panel talks to Home Assistant itself over your local network: once it is connected, nothing else needs to run, and your browser is needed only while you edit the dashboard.

## Create a token for the panel

The panel signs in to Home Assistant with a long-lived access token, which carries every permission of the account that created it.

1. In Home Assistant, create a dedicated user for the panel and put it in the **`system-users`** group.
   - Not an administrator: the panel needs nothing an administrator has.
   - Not the read-only group (`system-read-only`): such an account can read everything, so the dashboard looks right, but Home Assistant refuses every tap and nothing responds.
2. Sign in as that user, open the profile, and under **Security** create a long-lived access token.
3. Copy the token. Home Assistant shows it only once.

## Connect the panel

1. Open the editor and click **Integrations** in the top bar. The **Home Assistant** card is the first one.
2. Wait while the card reads `Looking for Home Assistant on this network…`.
   - If the panel finds instances, they are listed under `Discovered on this network`; click one to fill in its URL. A single instance fills the URL field by itself if the field is empty.
   - If none is found, the card reads `No instance was discovered. Enter its local URL manually.` This is normal when the panel and Home Assistant are on different network segments, or when Home Assistant does not advertise an internal URL.
3. In **Home Assistant URL**, enter the address you open Home Assistant at, for example `http://homeassistant.local:8123`:
   - It starts with `http://` or `https://`, and is at most 127 characters.
   - It has no user name (`http://user@host`), no `?query` and no `#fragment`. A trailing slash is fine.
   - It is the final address. If Home Assistant answers it with a redirect to somewhere else, the panel refuses to send the token there.
   - With `https://`, Home Assistant must present a certificate signed by a well-known public certificate authority. A self-signed certificate fails the test as unreachable.
4. Paste the token into **Long-lived access token** (at most 511 characters).
5. Click **Test and connect**. The button reads `Testing…` while the panel connects to Home Assistant and signs in with the token; this takes up to about 12 seconds.

On success the card reads `Connected. Home Assistant resources are now available in the tile picker.` and its status chip reads `online` once the panel has signed in. The panel stores the URL and token and reconnects by itself after a restart or a network outage. The editor never shows the stored token again.

Nothing is stored unless the test succeeds: a failed test leaves the previous URL, token and connection exactly as they were.

## Replace the token or disconnect

- **Replace:** with Home Assistant connected, the token field reads **New long-lived access token** and the button **Test and replace**. Enter a URL and a new token and click it; the same test runs, and only a successful one replaces the stored pair.
- **Disconnect:** click **Disconnect** and confirm `Disconnect Home Assistant and remove its stored token?`. The panel erases the URL and token and closes the connection; the card reads `Home Assistant disconnected.` Tiles bound to Home Assistant entities stay on the dashboard, dimmed, until you connect again.

## Bind a tile to an entity

1. Select a tile, or a system bar item, in the editor.
2. In **Provider**, choose **Home Assistant**. The option also shows its status, for example `Home Assistant — online`.
3. The picker reads `Loading resources…` while the panel fetches the entity list from Home Assistant.
4. Find the entity: type part of its name or ID in **Search resources**, or narrow the list with the area filter (**All areas** by default). Each entry shows the entity's name, then its area (`No area` when it has none) and its ID, with `· unavailable` when Home Assistant reports it unavailable right now. At most 80 matches are listed; search to narrow a longer list.
5. Click the entity. Its ID fills **Resource ID**. You can also type an ID there directly.

The list only offers entities the selected tile can show: a `light` tile is offered `light.*` entities, a `sensor` tile `sensor.*` and `binary_sensor.*`, and so on. Entities that Home Assistant has disabled are not offered.

The editor keeps the entity list for the rest of the editing session, so the next tile opens instantly. After five minutes, opening a picker refreshes the list in the background; reload the editor page to see an entity you have just added in Home Assistant at once. Connecting, replacing or disconnecting Home Assistant clears the list.

Many entities have no area. Areas come from the area of the entity or of its device in Home Assistant; an entity with neither is listed under `No area`.

## What each entity becomes on the panel

Five Home Assistant domains can be bound. Every other domain, such as `switch` or `climate`, is not offered and cannot be shown.

| Entity | Tile type | What the tile shows | What a tap does |
|---|---|---|---|
| `light.*` | `light` | on or off; brightness and colour temperature when the light supports them | toggles the light; brightness and colour temperature where the light supports them |
| `cover.*` | `cover` | position, and whether it is opening or closing | toggle, open, stop and close, each only if the cover supports it |
| `sensor.*` | `sensor` | the reading with its unit, or its text | nothing |
| `binary_sensor.*` | `sensor` | a word such as `Open` or `Closed`, chosen by the entity's device class | nothing |
| `scene.*` | `scene` | the scene's name | activates the scene |

- The name a tile shows by default is the entity's friendly name in Home Assistant.
- Which word a `binary_sensor` reads and which icon a sensor tile shows both come from the entity's device class. The tables are in [Which Home Assistant entities can be bound](../CONFIGURATION.md#which-home-assistant-entities-can-be-bound).
- A cover can be opened, stopped and closed, but not sent to a chosen position.
- A light that Home Assistant describes as on/off only (colour mode `onoff`) gets no brightness control.

## When the connection fails

### In the editor

Testing a URL and token can end with:

- `Home Assistant rejected this token.`: the token is wrong, expired or revoked.
- `The panel could not reach Home Assistant at this URL.`: nothing answered at that address within the time allowed, the TLS certificate was not trusted, or the address redirected elsewhere.
- `Enter an http:// or https:// Home Assistant URL.`: the URL is not one the panel accepts (see step 3 above).
- `The panel stopped answering while testing the connection.`: the editor waited 20 seconds without a reply from the panel.
- `Home Assistant could not be configured (<code>).`: anything else, with the panel's error code, for example `ha_busy` when the panel is testing one set of credentials and two more are already waiting, or `store_failed` when it could not save them. A second request sent while one is being tested waits its turn; if the test ahead of it runs to its 12-second limit, the two together pass the editor's 20 seconds and the second ends with `The panel stopped answering while testing the connection.`

Other messages on the card:

- `Home Assistant settings could not be loaded.`, followed by a code in brackets, or `The panel did not answer.`: the editor could not read the current connection when the dialog opened.
- `Home Assistant could not be disconnected.`, followed by a code in brackets: the panel did not complete the disconnect. With `(ha_busy)`, two requests were already waiting (connection tests, or a disconnect sent from another editor window) and nothing was removed; try again. With `(store_failed)`, the panel removed only part of the connection: close and reopen Integrations. If the card still has a **Disconnect** button, the token is still stored and the panel still uses it; try again. If it has none, Home Assistant is disconnected. With `(reload_failed)`, the connection was removed but the panel keeps the previous Home Assistant session until it restarts. With any other code, such as `(out_of_memory)`, nothing was removed; try again.
- `The panel did not confirm the disconnect. If it received it, it may still finish; close and reopen Integrations to check.`: no answer came, either at once (the panel could not be reached) or within 40 seconds. A disconnect sent while connection tests are running or waiting is done after them, so one the panel received can still complete after the editor stopped waiting.

The status chip on the card shows the panel's view of the connection: `unconfigured`, `connecting`, `online`, `offline` or `error`.

The picker can show:

- `Home Assistant is not configured on this panel yet. Open Integrations to connect it.`: no Home Assistant is connected. Connect it under **Integrations**.
- `The Home Assistant catalog is unavailable (provider_unavailable).`: the panel has Home Assistant credentials but is not connected right now. Wait for it to reconnect, or check the status in **Integrations**.
- `The Home Assistant catalog is unavailable (catalog_timeout).`: Home Assistant did not deliver the entity list within 30 seconds.
- `The Home Assistant catalog is unavailable (catalog_busy).`: another editor window is loading the list from the same panel, or loaded it less than 30 seconds ago and has not collected it. Click **Retry** in a moment.
- `The Home Assistant catalog is unavailable (<code>).` with another code, such as `ha_catalog_failed` or `ha_unavailable`: Home Assistant refused the request or the connection dropped while it was running.
- `The panel did not answer. Resource IDs can still be entered manually.`
- `No supported Home Assistant resources were found.`: Home Assistant has no entity in the five domains above.
- `No matching light resources. You can still type an ID above.` (with the tile's type): nothing matches the search or area.

Every error has a **Retry** link. You can always type an entity ID into **Resource ID** without the list.

### On the panel

- **Connection dropped** (Home Assistant restarting, Wi-Fi lost): the system bar's status line reads `HA OFFLINE`, then `HA CONNECTING` while the panel tries again, and Home Assistant tiles are dimmed and show a dash. The panel retries after 1 second, then waits 2, 4, 8, 15 and finally 30 seconds between attempts until Home Assistant answers. When it does, the tiles return to their current values without anything to do on your part.
- **Token rejected** (revoked, or the user deleted): the status line reads `HA ERROR` and the panel stops trying. Enter a new token under **Integrations**. A restart of the panel tries the stored token once more.
- **No token stored**: the status line reads `HA UNCONFIGURED`. A tile that has not received a value since the panel started shows a placeholder with its binding, such as `ha:light.kitchen`; one that has is dimmed.
- **Entity unavailable in Home Assistant**, or no longer present: that tile is dimmed and shows a dash; the others are unaffected. A `binary_sensor` that reports `unknown` counts as unavailable, so a door that has never reported does not read `Closed`.
- **A tap fails**: the tile shows the action as pending and then reverts to its last confirmed state with a brief error. If every tap fails while the dashboard otherwise looks right, the token belongs to a read-only account; see [Create a token for the panel](#create-a-token-for-the-panel).

The status line names only providers that have tiles bound, and reads `PROVIDERS ONLINE` when all of them are working.

## See also

- [Which Home Assistant entities can be bound](../CONFIGURATION.md#which-home-assistant-entities-can-be-bound): the `binary_sensor` words and the device class icons.
- [dashboard-user.md](dashboard-user.md): tiles, the system bar, and how pending, failed and unavailable tiles look.
- [editor-user.md](editor-user.md): the rest of the editor.
- [providers-user.md](providers-user.md): providers in general and what their statuses mean.
- [home-assistant-technical.md](home-assistant-technical.md): how the connection works.
