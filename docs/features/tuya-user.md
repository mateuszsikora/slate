# Tuya

Slate can show and control devices that live in the Smart Life or Tuya Smart app: lights, blinds and curtains, temperature and humidity sensors, and plugs that measure power. The panel reaches them through Tuya's own cloud, so nothing else has to run in your home, but the panel then sends requests to Tuya's servers over the internet, and the devices work on the panel only while the Tuya cloud and your Tuya cloud project do. Nothing is sent to Tuya until you connect an account.

## Prepare a Tuya cloud project

The panel does not sign in with your app password. It uses a Tuya cloud project, the kind a developer creates at iot.tuya.com, with your app account linked to it. You need four things from it:

| What | Where it comes from |
|---|---|
| **Region** | the data centre the cloud project uses |
| **Access ID** | the cloud project's access ID, at most 32 characters |
| **Access Secret** | the cloud project's access secret, at most 64 characters |
| **App account UID** | the UID of the Smart Life or Tuya Smart app account linked to the project, at most 64 characters of letters, digits, `-`, `_`, `.` and `~` |

The project's cloud development plan and its API subscriptions must be active: an expired or missing plan is reported as a quota problem, both when you connect and later while the panel runs.

TODO(maintainer): the steps on iot.tuya.com that create the project, link the app account and show the UID, and the names of the cloud services the project must subscribe to; none of this is in the code.

## Connect the panel to Tuya

1. In the editor, open **Integrations** in the top bar.
2. In the **Tuya** card, choose the **Region**. The choices are `Europe (eu)` (the default), `Americas (us)`, `China (cn)`, `India (in)`, `US East Azure (ueaz)` and `EU West Azure (weaz)`.
3. Enter the **Access ID**, the **Access Secret** and the **App account UID**. **Test and connect** stays disabled until all three are filled in.
4. Select **Test and connect**. The button reads `Testing…` while the panel signs in to the Tuya cloud and lists the account's devices, which can take up to about 20 seconds; the editor waits 25 seconds.

The panel stores the credentials only after that test succeeds. When it does, the card says `Connected. Tuya resources are now available in the tile picker.` and the Access ID and Access Secret fields are cleared. The panel never gives the Access ID or Access Secret back; the editor shows the region and the UID it has.

A failed test leaves whatever was stored before in place. What the card says then is listed under [Messages when connecting](#messages-when-connecting).

TODO(maintainer): which of these messages a project in a different region's data centre produces.

## Replace or disconnect the account

- **Replace:** with an account connected, the secret field is labelled **New Access Secret** and the button **Test and replace**. Enter all three fields again and select it. The new credentials are tested in the same way and replace the old ones only if the test succeeds.
- **Disconnect:** select **Disconnect** and confirm `Disconnect Tuya and remove its stored credentials?`. The panel erases the credentials and stops talking to Tuya at once; the card says `Tuya disconnected.` Tiles bound to Tuya devices stay on the dashboard, dimmed.

A factory reset of the panel also erases the Tuya credentials.

## Put a Tuya device on a tile

1. Select a tile, or a bound item in the system bar.
2. Under **Provider**, choose `Tuya — <status>`.
3. Pick the device from the list. Each entry shows the name from the app, then `No area · <device id>`. Use **Search resources** to filter by name or id; the list shows at most 80 matches.
4. Publish the dashboard.

There is no **Resource ID** field for Tuya: a Tuya device can only be chosen from the list. The list shows only devices the panel can use and only those that fit the tile's type. A device the cloud will not describe is left out, and an account with more than 256 entries shows the first 256. The list is read from the Tuya cloud and kept for a minute; on the first opening the editor waits up to a minute while the panel builds it.

What each kind of device becomes:

| In the app | On the panel | What a tile can do |
|---|---|---|
| Light | `light` | on and off; brightness and colour temperature when the device has them |
| Curtain or blind | `cover` | open, stop and close; shows the position when the device reports it |
| Temperature and humidity sensor | two `sensor` entries: `<name>` for temperature in °C and `<name> humidity` in % | read only |
| Plug that measures power | `sensor`, power in W | read only: the panel cannot switch the plug |

- A plug that does not measure power, and any other kind of device, does not appear in the list.
- Colour temperature is shown in kelvin on a 2700 to 6500 K scale, an approximation: Tuya does not say what a bulb's real range is.
- A 1×1 `cover` tile works for a cover that takes open and close commands and reports its position. The panel never sees a Tuya cover moving, so a tap goes by the last position it read: a closed cover opens, and one that is open at all closes. That position can be a few seconds old: if the app or a wall switch moved the cover since, the tap can go the other way. A second tap while the cover travels does not stop it: one going down normally keeps going down, and one going up from closed turns around once the panel has read a position above 0. To stop a cover, use a 1×2 or 2×1 tile, which has a stop button. A cover without position or commands cannot be operated from a 1×1 tile at all. TODO(owner): confirm that a supported cover reports `percent_state` 0 when closed; the 1×1 direction depends on it, and a cover that reports the inverse would get the opposite command.
- A tile without its own `label` shows the name the device had in the app when the panel first read it after starting. A rename in the app shows after the panel restarts.

## What you see

### On the panel

- **Normal operation.** The panel asks the cloud for each bound device's state in turn, then waits five seconds before the next round, so a change made in the app or at the device appears after that. Taps are sent in the order you made them, ahead of the next round, and the device is read again as soon as the cloud accepts the command.
- **A tile that shows `tuya:<device id>`** has never received a reading: the panel is still starting, the account is not connected, the device is no longer in the linked app account, or it is a kind the panel cannot use.
- **A dimmed tile** keeps its last reading and is shown as stale or unavailable: the panel cannot reach the cloud, the cloud refuses the credentials or the project's plan, the account was disconnected, or that one device stopped answering. It comes back by itself once the cloud answers again.
- **A tap that fails** puts the tile back as it was. A tap fails when the cloud does not accept it within three seconds, when the panel is off Wi-Fi, or when the panel is not signed in to the cloud at that moment, which the next round repairs. A failed tap does not change the provider's status. A 1×1 light tile the panel has not read yet shows `tuya:<device id>` and cannot be tapped, so nothing is sent and nothing is put back.
- **The system bar.** On a dashboard without a configured system bar, the bar reads `PROVIDERS ONLINE` while everything is fine and names a provider with bound tiles that is not, for example `TUYA OFFLINE`, `TUYA ERROR`, `TUYA CONNECTING` or `TUYA DEGRADED`. A configured `badge` item for Tuya without its own `label` reads `Tuya`.

Right after the panel starts, Tuya can show as offline until the panel's clock has synchronised, because the cloud refuses requests with a wrong time.

TODO(maintainer): whether the Tuya cloud keeps answering with the last known state for a device that has lost power, in which case its tile does not go stale.

### In the Integrations dialog

The Tuya card shows the status as a chip (`unconfigured`, `connecting`, `online`, `degraded`, `offline` or `error`) and a line under it:

| Line | Means |
|---|---|
| `Tuya status: <status>.` | the status, with no more specific diagnosis |
| `Tuya rejected the stored credentials. Reconnect with a valid Access ID and Secret.` | the cloud refused the stored credentials |
| `The Tuya cloud subscription or quota is unavailable. Check the project at iot.tuya.com.` | the project's plan or an API subscription is missing, expired or used up |

`online` means every bound device answered; `degraded` that some did, or that they all did but the device list could not be refreshed; `offline` that the panel is off Wi-Fi, the cloud did not answer, or no bound device answers any more; `error` that the cloud refused the credentials or the plan, or that no bound device has ever answered. The line goes back to `Tuya status: online.` once the problem is gone.

If the card cannot read the settings it says `Tuya settings could not be loaded. (<code>)`, or `The panel did not answer.`

### In the device list

| Message | Means |
|---|---|
| `Loading devices from the Tuya cloud… This can take up to a minute on an account with many devices.` | the panel is reading the device list from the cloud |
| `Showing saved resources while the Tuya catalog refreshes…` | the list is older than a minute; the old one is shown until the new one is ready |
| `The Tuya catalog is still loading. Try again in a moment.` | the list was not ready after a minute; select **Retry** |
| `The Tuya catalog refresh failed.` | the cloud refused or did not answer; select **Retry**. The last complete list, if any, is still shown |
| `No supported Tuya resources were found.` | the account has no device the panel can use |
| `No matching supported <type> resources.` | nothing in the list fits the tile's type or the search |
| `Tuya is not configured on this panel yet. Open Integrations to connect it.` | no account is connected |
| `The panel did not answer. Tuya resources must be chosen from its catalog.` | the panel itself did not answer |
| `The Tuya catalog is unavailable (<code>).` | any other failure; `malformed_catalog` means the panel's answer could not be understood, which is never shown as an empty account |

### Messages when connecting

| Message | Cause |
|---|---|
| `Tuya rejected those credentials.` | the Access ID and Access Secret do not match, or the cloud refused the token |
| `Tuya cloud subscription or quota problem — check iot.tuya.com.` | the project's plan or an API subscription is missing, expired or used up, or the cloud denied permission |
| `Could not reach the Tuya cloud.` | the panel could not reach or understand the cloud, the cloud refused with an error other than the two above, or the account's device list is too large for the panel to read |
| `The app account UID is the ID shown on iot.tuya.com under the linked app account, not an e-mail address.` | the UID contains a character other than letters, digits, `-`, `_`, `.` and `~`, or is just `.` or `..` |
| `Check the four fields.` | a field is empty or too long |
| `Panel busy — try again.` | another Tuya change is already being processed |
| `The panel stopped answering while testing the connection.` | the panel did not answer within 25 seconds |
| `Tuya could not be configured (<code>).` | anything else, for example `stale_configuration` when another change was made after this one and before it was stored; the newer change wins |

If disconnecting fails the card says `Tuya could not be disconnected. (<code>)`, `The panel did not answer.`, or, for a failure that carries no code, `Tuya could not be disconnected.` After `store_failed` some credential fields can remain on the panel even when Tuya already shows as `unconfigured`; select **Disconnect** again while the card still offers it, or connect an account, which replaces all four fields.

## See also

- [Tuya technical document](tuya-technical.md): how the provider works.
- [Which Tuya devices can be bound](../CONFIGURATION.md#which-tuya-devices-can-be-bound): bindings written by hand.
- [Providers](providers-user.md) and [the dashboard](dashboard-user.md): provider states and how a stale tile looks.
- [Editor](editor-user.md): the rest of the Integrations dialog and the resource picker.
