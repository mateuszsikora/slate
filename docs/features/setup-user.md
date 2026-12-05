# Setup

Setup puts a panel on your Wi-Fi network and keeps it reachable afterwards. A panel that has no network, or has lost the one it had, opens its own small Wi-Fi network called `slate-<mac6>` and serves a setup page on it, so you can always reach it from a phone or a laptop without a cable. Once it has joined your network it answers at the address on its screen and at `slate-<mac6>.local`. Installing the firmware comes first and is described in the [README](../../README.md#install); the [README's first-run summary](../../README.md#first-run) is the short version of this page.

`<mac6>` is the last six hex digits of the panel's MAC address, for example `slate-a1b2c3`. The same name is the setup network, the `.local` name and the name the panel reports to your router.

## Join the setup network

A panel with no stored network opens the setup network as soon as it starts. Its screen shows a full-screen card:

- `CONNECT THIS PANEL`
- `1   Scan to join slate-<mac6>`, next to a QR code. Scanning it with a phone camera joins the setup network in one step.
- `No Wi-Fi password is required.`, or `Password   <passphrase>` if a setup-network password has been set (see [Protect the editor and the setup network](#protect-the-editor-and-the-setup-network), including when the card and the network disagree).
- `2   Open http://192.168.4.1`
- `If your phone closes its setup window, type that address in a browser.`
- a line saying why the panel is in setup (see [What the panel shows](#what-the-panel-shows)).
- `Recovery: hold anywhere on the screen for 10 seconds to erase all settings.`

Steps:

1. Join `slate-<mac6>` from a phone or laptop, by scanning the QR code or from the Wi-Fi settings.
2. Most phones open the setup page by themselves. If yours does not, or it offers to leave the network because it has "no internet", stay connected and open `http://192.168.4.1` in a browser.

The setup network accepts up to four devices at once. The screen stays fully lit while the setup card or banner is showing, whatever the brightness schedule says ([brightness](brightness-user.md)).

## Choose a network

The setup page is titled with the panel's name and shows three steps: `1 · Join`, `2 · Choose`, `3 · Finish`.

1. Under **Networks**, wait for the list. It shows the 2.4 GHz networks the panel saw when the setup network opened, strongest first, each name once, with a signal-strength icon and its security (`open`, `wep`, `wpa`, `wpa2`, `wpa3`, `enterprise` or `unknown`). Under the list, `Seen just now.` or `Seen <n> min ago.` says how old the list is.
2. Tap your network. For a network that is not `open`, type its password in **Password** (up to 63 characters). Networks that need a username (`enterprise`) cannot be joined; the page has no field for one.
3. If your network is not listed, press **Scan again**. The button reads `Scanning, a few seconds…` and the page says `The panel may pause this page while its radio scans.` If the panel is busy trying a stored network at that moment, the list it returns is the earlier one. For a hidden network, press **Enter a name manually** and type it in **Network name** (up to 32 characters) along with its password; a network typed by name needs a password unless it is the network already stored.
4. Optionally open **Addressing**, **Web editor access** or **Recovery network security** (sections below).
5. Press **Join network**. The button reads `Sending…`, and the page then says:
   - `Look at the panel.`
   - `The panel is joining <network>. It shows the address to open when it succeeds, and the reason if it does not.`
   - `This page cannot report the result: the panel has one radio, and it leaves this network the moment it joins the other one.`

The page cannot tell you whether it worked: when the panel joins your network, the setup network drops your phone. Look at the panel. **Choose a different network** returns to the list.

If the panel was already set up for a network and is back in setup because that network failed, the page opens with the reason at the top (see [Messages on the setup page](#messages-on-the-setup-page)) and `Everything you typed is still stored, so correcting it is one field.` Choosing the same network again and leaving **Password** empty keeps the stored password.

## Use a fixed address

The panel gets its address from your router unless you choose otherwise. A DHCP reservation on the router is the simpler way to pin the address; use a fixed address only on a network without a DHCP server or where you cannot reserve one.

1. Open **Addressing** and set **How this panel gets its address** to `A fixed address I choose` (the default is `Automatically, from the router`).
2. **Address and prefix**: the address with its prefix length, for example `192.168.1.42/24`. The prefix must be between 8 and 30, and the address must not be the first or last address of that subnet.
3. **Gateway**: your router's address, for example `192.168.1.1`. It must be another address in the same subnet.
4. **DNS servers, separated by commas**: up to three addresses. Optional.
5. Press **Join network**.

The panel tests a fixed address before keeping it. After joining, it checks that no other device already uses the address and that the gateway answers, for up to about fifteen seconds. If either check fails it switches to an automatic address from the router, keeps what you typed, and marks it failed. The panel's screen then shows the automatic address, not the fixed one. Once a fixed address has passed the test it is kept, and a router that is down at a later start is retried like any other outage.

The next time you open the setup page, **Addressing** opens by itself with what you typed and the reason above it: `The panel could not reach <gateway>, so it went back to an automatic address. Correct the gateway and submit again.` or `<address> is already in use on that network, so the panel went back to an automatic address. Pick a different address.` A stored fixed address is pre-filled only for the network it was set for; choosing a different network switches the form back to automatic.

## Protect the editor and the setup network

Both settings are sent with **Join network** and are optional. Leaving a field empty keeps the current setting.

- **Web editor access** (open by default): **New administrator PIN** takes 4–12 digits. With a PIN, the editor asks for it every time it is opened; without one, anyone on your network can open the editor. **Do not require a PIN** removes an existing PIN. Setting or removing the PIN signs out any open editor. A forgotten PIN can only be cleared by a [factory reset](#factory-reset). What the PIN protects is described in the [README](../../README.md#administrator-access).
- **Recovery network security**: the setup network is open by default. **New setup password** (8–63 characters) protects future setup sessions; the panel prints it on its screen next to the QR code, and the QR code carries it. **Make the setup network open next time** removes it. The setup network that is open right now does not change until it is next opened. The setup card can run ahead of it: if the join then fails and the panel's reason for being in setup changes (for example from `No network is configured.`), the card or banner is redrawn with the new setting, so it shows the new password and a QR code that carries it while the network is still open, or `No Wi-Fi password is required.` while the network still wants the old password. Join with the setting the network had when you joined it.

A setup-network password can also be built into the firmware; see [setup, technical](setup-technical.md#configuration).

## Find the panel afterwards

When the panel joins your network the setup card disappears. A panel with no dashboard yet shows `Open http://<address>` and `Scan to open the editor` next to a QR code; scanning it opens the editor ([editor](editor-user.md)).

The panel can be reached at:

- its address, shown on that screen, for example `http://192.168.1.42`;
- `http://slate-<mac6>.local`, from any device that resolves `.local` names. This also works on the setup network, before the panel has joined yours. The editor tries this name by itself when a remembered address stops answering.
- the name `slate-<mac6>` in your router's list of connected devices.

The panel also announces itself as a web service (`_http._tcp`), so network browsers list it under `slate-<mac6>`.

## When the network goes away later

A panel that was working keeps its dashboard on screen when the network drops. Tiles fed over the network are marked stale ([providers](providers-user.md)), and the panel retries on its own: after 1, 2, 4, 8 and 15 seconds, then every 30 seconds for as long as it takes.

- **Back within five minutes:** nothing else happens.
- **Still down after five minutes:** the setup network opens alongside the dashboard, and a banner appears over it: `NETWORK OFFLINE`, `Scan to join slate-<mac6>`, `No Wi-Fi password` or `Password: <passphrase>`, `Or open http://192.168.4.1`, and the reason, next to a QR code. The panel keeps trying your network the whole time. When it comes back, the banner and the setup network disappear without anyone touching the panel.

At start-up with a stored network, the panel tries three times (about 30 seconds at most per try). If all three fail, the setup network opens with the full-screen card and the reason; the network and password stay stored and the panel goes on retrying. While a phone or laptop is connected to the setup network, the panel retries every 30 seconds rather than sooner, so the setup page stays usable.

## Get back to setup

You need setup again when you change your router, its name or its password.

- **Wait.** If the old network is gone, the setup network opens by itself after five minutes (see above). Join it and choose the new network.
- **Forget the network over the API.** `DELETE /api/v1/wifi` with an editor session forgets the network, the password and any fixed address, and the panel opens the setup network at once with `No network is configured.` on screen. The reply may not arrive, because the panel leaves the network as it answers. See [`API.md`](../API.md#post-wifi).
- **Factory reset**, below.

## Factory reset

A factory reset erases the dashboard, the stored network and password, any fixed address, the administrator PIN, the setup-network password, the integrations and their keys, and restarts the panel in setup.

- **On the panel:** hold a finger anywhere on the screen for 10 seconds; there is no confirmation step. What the screen shows meanwhile is in [panel-user.md](panel-user.md#hold-the-screen-for-10-seconds-factory-reset).
- **From the editor or the API:** see [editor](editor-user.md) and [`POST /factory_reset`](../API.md#device-controls).

Either way the panel restarts with the setup card.

## What the panel shows

The last line of the banner, and the line above `Recovery: …` on the setup card, says why the panel is in setup. `<network>` is the network it was set up for.

| On screen | Meaning | What to do |
|---|---|---|
| `No network is configured.` | Nothing is stored: first start, after a factory reset, or after the network was forgotten. | Choose a network. |
| `Wrong password for "<network>".` | The network rejected the password. | Choose the same network and type the password again. |
| `"<network>" is not in range.` | The panel cannot see the network. 5 GHz-only networks are never seen. | Check the name, move the panel or the router closer, or enable 2.4 GHz. |
| `Joined "<network>", but the router gave no address.` | The panel joined but the router's DHCP server did not answer within 15 seconds. | Check the router's DHCP, or use a fixed address. |
| `"<network>" did not answer.` | The join attempt failed for another reason or timed out. | Check that the router is on, then wait or try again. |
| `Joined "<network>", but its gateway did not answer.` | A fixed address failed its test because the gateway did not answer, and the panel could not switch to an automatic address. | Correct the gateway. |
| `The requested address is already in use on "<network>".` | Another device answered for the fixed address, and the panel could not switch to an automatic address. | Pick another address. |
| `Could not connect to "<network>".` | Start-up attempts failed with no more specific reason. | Check the network and try again. |
| `"<network>" is unavailable; reconnecting automatically.` | The network has been gone for five minutes, with no more specific reason. | Wait, or choose another network. |

The full-screen card is used at start-up and after the network was forgotten; the banner over the dashboard is used when a working network went away. If a second attempt fails for the same kind of reason as the first, the screen may keep the earlier line; the setup page shows the current reason.

## Messages on the setup page

Reasons shown at the top of the page when the panel is back in setup:

- `Wrong password for <network>.`
- `<network> is not in range.`
- `Joined <network> but the router gave no address.`
- `<network> did not answer.`
- `Joined <network> but <gateway> did not answer.`
- `<address> is already taken on <network>.`

The network list:

- `Looking for nearby networks…` while the list loads.
- `The panel has not swept the band yet.` when no scan has been taken.
- `No networks found. Enter a name manually, or scan again.`
- `The panel did not answer the scan. Enter a name manually.`

When **Join network** is refused, the reason appears above the button:

| Message | Cause |
|---|---|
| `Enter a network name.` | No network was chosen or typed. |
| `Enter the password for that network.` | A protected or typed network was chosen with an empty password, and it is not the network already stored. |
| `That name is longer than a network name can be.` | More than 32 bytes. |
| `That password is longer than WPA2 allows.` | More than 63 bytes. |
| `A setup network password needs at least 8 characters.` | **New setup password** is 1–7 characters. |
| `That setup network password is longer than WPA2 allows.` | **New setup password** is more than 63 bytes. |
| `Use 4–12 digits for the administrator PIN.` | The PIN is not 4–12 digits. |
| `The addressing in that request is not valid.` | The addressing was malformed. |
| `That address is not a host address on its own subnet.` | The address or prefix is malformed, the prefix is outside 8–30, or the address is the first or last of its subnet. |
| `That gateway is not a usable host on the same subnet as the address.` | The gateway is missing, malformed, outside the subnet, the first or last address of it, or the panel's own address. |
| `One of those DNS servers is not an address.` | A DNS server is malformed, or more than three were given. |
| `Nothing was sent. Try again.` | The request arrived empty or unreadable. |
| `The request did not arrive in one piece. Try again.` | The connection dropped while sending. |
| `That request is too large.` | The request was over 511 bytes. |
| `The panel could not save the credentials.` | The panel could not write its storage. |
| `This panel wants a token for that. Open the page over the setup network.` | The request did not arrive over the setup network. |
| `The panel refused that (<code>).` | Any other refusal, with its code. |

## See also

- [README: installing and first run](../../README.md#first-run)
- [Setup, technical](setup-technical.md)
- [Editor](editor-user.md), [brightness](brightness-user.md), [panel](panel-user.md)
- [`API.md`: `POST /wifi`, `GET /wifi/scan`, `DELETE /wifi`](../API.md#post-wifi)
