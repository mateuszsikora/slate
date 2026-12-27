# Setup, technical

How a panel gets onto a network and stays reachable: the station and its state machine (`slate_wifi`), the setup access point, its page, its three `/wifi` routes and its captive DNS responder (`slate_setup`), and the `slate-<mac6>.local` advertisement (`slate_mdns`). The reasoning is [DESIGN.md §9](../DESIGN.md#9-first-run-and-the-setup-access-point) and [§4.3](../DESIGN.md#43-authentication); the wire format of `GET /wifi/scan`, `POST /wifi`, `DELETE /wifi` and `/info.network` is [`API.md`](../API.md#post-wifi). What the user sees is in [setup-user.md](setup-user.md).

## Data flow

### Boot order

`firmware/main/main.c` brings the three components up in an order that matters:

1. `provision_setup_ap()` writes the build-time setup-network passphrase, if any (see [Configuration](#configuration)).
2. `start_api()` calls `slate_setup_init()` after `slate_api_init()`. It creates the `slate_setup` task, registers the routes and subscribes to `SLATE_WIFI_EVENT` **before** the station exists: `SLATE_WIFI_EVENT_SETUP_REQUESTED` is posted once, milliseconds after `slate_wifi_init()` finds NVS empty, and a subscriber that arrives later never raises an access point.
3. `start_network()` registers `main.c`'s `network_event()` logger, then calls `slate_wifi_init()`, the providers' `*_start()`, `slate_mdns_init()` and `slate_ha_start()`. If `slate_wifi_init()` fails, `start_network()` returns before mDNS and the providers.

Every other failure here is logged and the boot continues. The one exception is the `network_event()` registration, which is `ESP_ERROR_CHECK`ed: if it fails, the panel aborts and restarts.

### The station: `slate_wifi`

`slate_wifi_init()` creates the station netif, sets its DHCP hostname to `slate_store_device_name()`, initialises the driver with `esp_wifi_set_storage(WIFI_STORAGE_RAM)` (so the driver keeps no copy of the credentials in `nvs.net80211`), sets `WIFI_MODE_STA` once, starts the radio, calls `slate_store_set_rf_active(true)` and starts `station_task` (task `slate_wifi`, stack 4096, priority 5, queue depth 8). The driver's `WIFI_EVENT_STA_CONNECTED`/`STA_DISCONNECTED` and `IP_EVENT_STA_GOT_IP` are turned into `MSG_ASSOCIATED`, `MSG_DISCONNECTED` (with the reason code) and `MSG_GOT_IP` on that queue; `slate_wifi_connect()` and `slate_wifi_forget()` add `MSG_APPLY` and `MSG_FORGET`. The whole state machine is `station_task`; nothing else changes the station's state.

| `slate_wifi_state_t` | When |
|---|---|
| `SLATE_WIFI_STATE_STOPPED` | before `slate_wifi_init()` |
| `SLATE_WIFI_STATE_UNCONFIGURED` | no credentials in NVS; waits for `MSG_APPLY` |
| `SLATE_WIFI_STATE_CONNECTING` | an attempt since boot or since new credentials, before the first success |
| `SLATE_WIFI_STATE_CONNECTED` | associated and addressed |
| `SLATE_WIFI_STATE_RETRYING` | an attempt after a connection was lost |
| `SLATE_WIFI_STATE_FAILED` | set when the third cold-boot attempt fails; the next attempt sets `CONNECTING` again |

The state name (`slate_wifi_state_str()`) is used only in logs; the API and the screen use `last_error`.

**One attempt** (`attempt_connect()`): read the SSID and passphrase from NVS on every attempt, `esp_wifi_set_config(WIFI_IF_STA)` with the driver's default auth threshold (so open networks associate), zero both passphrase copies, apply the addressing (`apply_addressing()`, below), `esp_wifi_connect()`, then wait:

- no `MSG_ASSOCIATED` within `ASSOC_TIMEOUT_MS` (15 s): `auth_timeout`;
- associated, no `MSG_GOT_IP` within `DHCP_TIMEOUT_MS` (15 s) after association: `no_ip`;
- `MSG_DISCONNECTED`: `error_from_reason()` maps the driver's reason to `not_found` (`NO_AP_FOUND` and its three variants), `bad_password` (`AUTH_FAIL`, `MIC_FAILURE`, `4WAY_HANDSHAKE_TIMEOUT`, `GROUP_KEY_UPDATE_TIMEOUT`, `IE_IN_4WAY_DIFFERS`, `HANDSHAKE_TIMEOUT`, `802_1X_AUTH_FAILED`) or `auth_timeout` (everything else);
- `MSG_GOT_IP` while associated: connected. A `MSG_GOT_IP` before `MSG_ASSOCIATED` is ignored, because `esp_netif_set_ip_info()` can post one for the previous link.
- `MSG_APPLY`/`MSG_FORGET`: start over.

On the timeout paths `abandon_attempt()` calls `esp_wifi_disconnect()` and waits up to `SETTLE_MS` (500 ms) for the resulting `MSG_DISCONNECTED`, so it is not read as the next attempt failing.

**The loop** (`station_task()`):

- **No credentials** (`slate_store_wifi_is_configured()` false): `reset_attempts()`, `apply_dhcp()` (drops any address left from a forgotten network), state `UNCONFIGURED`, `request_setup(SLATE_WIFI_SETUP_NO_CREDENTIALS)`, then block until `MSG_APPLY` or `MSG_FORGET`. The radio stays up for the access point and the scan.
- **Connected**: `s_attempts = 0`; `last_error` is cleared unless it is `gateway_unreachable` or `address_in_use`, which survive the DHCP connection they caused until new credentials arrive. Post `SLATE_WIFI_EVENT_CONNECTED`, then `release_setup()`, then `wait_for_loss()`. On loss: state `RETRYING`, `lost_at` recorded, `SLATE_WIFI_EVENT_DISCONNECTED` posted once per loss (not per retry).
- **Failed**: `s_attempts++`. Before any success since boot or since new credentials, the third failure (`COLD_BOOT_ATTEMPTS`) sets `FAILED`, posts `SLATE_WIFI_EVENT_DISCONNECTED` and `request_setup(SLATE_WIFI_SETUP_CONNECT_FAILED)`. After a success, any failure at least `STATION_LOST_GRACE_US` (5 min) after `lost_at` calls `request_setup(SLATE_WIFI_SETUP_STATION_LOST)`. Then wait `BACKOFF_MS[min(attempts-1, 5)]`: 1, 2, 4, 8, 15, 30 s, then 30 s indefinitely.
- **New credentials** at any point (`MSG_APPLY`, `MSG_FORGET`): `reset_attempts()` (attempts, `last_error`, address), and the cold-boot rule applies again.

`sleep_or_restart()` waits out the backoff in 1 s slices for the steps below the ceiling and returns early on new credentials. While `setup_client_attached()` (the setup access point was requested and `esp_wifi_ap_get_sta_list()` reports a client) the wait is stretched to the ceiling, 30 s, so that attempts do not keep taking the radio off the access point's channel under the person using the page. It never skips an attempt.

`request_setup()` posts `SLATE_WIFI_EVENT_SETUP_REQUESTED` with a `slate_wifi_setup_reason_t` when none is outstanding, the reason changed, or the station restarted since the last post (`reset_attempts()` sets `s_setup_restarted`: new credentials from `POST /wifi`, or none after `DELETE /wifi`); `release_setup()` posts `SLATE_WIFI_EVENT_SETUP_RELEASED` only if one is outstanding, after `CONNECTED`. Nothing in `slate_wifi` observes either event, and it never writes the Wi-Fi mode after start: raising the access point cannot stop the station trying ([DESIGN.md §9.4](../DESIGN.md#94-when-the-network-goes-away-later)).

### A static address proves itself

The stored addressing is read from NVS at every attempt (`apply_addressing()`). A state for which `slate_ipv4_state_is_applied()` holds is put on the interface by `apply_static()` (stop the DHCP client, set address, mask from the prefix and gateway, clear every lwIP resolver slot with `clear_dns()`, then set up to three servers into `ESP_NETIF_DNS_MAIN`, `BACKUP`, `FALLBACK`); otherwise, or if `apply_static()` fails, `apply_dhcp()` (stop the client, zero the address, start the client, clear the resolvers including the fallback slot). The address goes on before `esp_wifi_connect()`, because esp_netif posts `IP_EVENT_STA_GOT_IP` for a static address from the connected action.

`slate_wifi_connect()` stores any static configuration as `SLATE_IPV4_STATIC_PENDING`, whatever the caller passed. When `MSG_GOT_IP` arrives on an association with a pending configuration, `run_trial()` runs for at most `TRIAL_MS` (15 s):

1. `etharp_cleanup_netif()` so no stale entry answers.
2. Duplicate check: `TRIAL_CONFLICT_TRIES` (3) `etharp_request()`s for the panel's own address, `TRIAL_TICK_MS` (400 ms) apart; an ARP entry from a MAC other than the station's is `TRIAL_ADDRESS_IN_USE`.
3. Gateway check: `etharp_request()` for the gateway every 400 ms until the deadline; any stable entry (`etharp_find_addr()`) is `TRIAL_CONFIRMED`, the deadline is `TRIAL_GATEWAY_UNREACHABLE`.

All lwIP calls go through `esp_netif_tcpip_exec()`. `MSG_DISCONNECTED`, `MSG_APPLY` or `MSG_FORGET` during the trial (`trial_wait()`) interrupts it and is handled as it would have been without it. Confirmed: `slate_store_ipv4_set_state(…, SLATE_IPV4_STATIC_CONFIRMED)` and connected; a confirmed configuration is applied on every later boot and never trialled again. Failed: `last_error` and the stored state become `gateway_unreachable` or `address_in_use`, the configuration is kept, the address is cleared, `apply_dhcp()` runs on the live association and the attempt waits another 15 s for a lease, which ends as connected over DHCP or as `no_ip`. `slate_store_ipv4_set_state()` refuses a verdict for a configuration that has been replaced since (`generation`), so a `POST /wifi` during a trial cannot be stamped with the old verdict. The deviation from RFC 5227 (announce, then watch, instead of probing from `0.0.0.0`) and the proxy-ARP limit are explained in [DESIGN.md §9.6](../DESIGN.md#96-a-static-address-proves-itself-before-it-is-kept).

`slate_wifi_status()` reports `ipv4_static` from `esp_netif_dhcpc_get_status()` (client stopped), not from the stored configuration, which is what `/info.network.ipv4.mode` reports.

### The access point: `slate_setup`

`wifi_event()` in `slate_setup.c` turns `SETUP_REQUESTED` and `SETUP_RELEASED` into `MSG_RAISE` and `MSG_RELEASE` on a queue (depth 4, never blocking the event loop) read by `setup_task` (task `slate_setup`, stack 4096, priority 4, below the station's 5).

`raise_ap(reason)`:

1. If the access point is already up, only `present_setup_card()` runs again (the reason changed, or a submission failed). `configure_ap()` does not, so the network keeps the authentication it came up with, while the redrawn card reads `setup_ap_pass` afresh: after a `POST /wifi` that changed `setup_password` and a join that failed, the card shows the new passphrase and a `WIFI:T:WPA` QR for a network that is still open, or `nopass` for one that still wants the old passphrase. The two agree again the next time the access point is raised.
2. `create_ap_netif()` on first use: `esp_netif_create_default_wifi_ap()`, DHCP server option `ESP_NETIF_DOMAIN_NAME_SERVER` with `192.168.4.1` as the DNS server, and `ESP_NETIF_CAPTIVEPORTAL_URI` (RFC 8910, option 114) set to `http://192.168.4.1`.
3. `esp_wifi_set_mode(WIFI_MODE_APSTA)`, then `configure_ap()`: SSID `slate_store_device_name()`, channel `AP_CHANNEL` (1; the driver moves it to the station's channel when the station associates), `AP_MAX_CLIENTS` (4), open unless `setup_ap_pass` holds at least 8 characters, then `WIFI_AUTH_WPA2_PSK`. On failure the mode goes back to `WIFI_MODE_STA`.
4. Check that the interface came up on `SLATE_SETUP_AP_ADDRESS` (`192.168.4.1`, defined in `slate_api.h`), which the token exception and the DNS bind are keyed on.
5. `present_setup_card(reason)`: fills a `slate_display_setup_t` (network name, `192.168.4.1`, the stored passphrase if it is at least 8 characters, `banner` for `SLATE_WIFI_SETUP_STATION_LOST`, and the message from `setup_message()`, see [Failure modes](#failure-modes)), calls `slate_display_setup_show()` and logs the same facts. The card and banner layout, and the `WIFI:T:nopass;S:<ssid>;;` or `WIFI:T:WPA;S:<ssid>;P:<pass>;;` join QR, are `slate_display`'s ([panel-technical.md](panel-technical.md)); while it is shown the backlight is held at full ([brightness-technical.md](brightness-technical.md)).
6. Log free internal DMA-capable memory, `slate_setup_dns_start()`, and one `slate_setup_scan()`.

`release_ap()` sets `WIFI_MODE_STA` first; only if the driver accepts it does it stop the DNS responder, destroy the netif and call `slate_display_setup_hide()`. If the mode change fails, `setup_task` retries every `RELEASE_RETRY_MS` (1 s) with the access point still working, because `SETUP_RELEASED` is posted only once.

**Scan cache.** `slate_setup_scan()` runs an active sweep (60–150 ms per channel) under `s_scan_lock` and rebuilds `s_scan` (`SLATE_SETUP_SCAN_MAX`, 20 rows) from up to 20 driver records: hidden SSIDs dropped, one row per SSID with the strongest signal kept, sorted by RSSI. It runs when the access point comes up and on `GET /wifi/scan?rescan=1`. `ESP_ERR_WIFI_STATE` (the station mid-association) leaves the cache as it was and the request is answered from it. `scan_handler()` maps `wifi_auth_mode_t` to `open` (also OWE), `wep`, `wpa`, `wpa2`, `wpa3` (also WPA3-EXT and mixed modes), `enterprise` (every enterprise mode) or `unknown`, and reports `age_s` from `slate_setup_scan_copy()`.

### The setup page and routes

`slate_setup_api_init()` registers:

| Route | Handler | Authentication |
|---|---|---|
| `GET /` on the access point | `page_handler()`, through `slate_api_register_root(SLATE_API_ROOT_SETUP_AP, …)` | none; the editor answers `GET /` on every other interface |
| `GET /api/v1/wifi/scan` | `scan_handler()` | `SLATE_API_AUTH_SETUP_AP` |
| `POST /api/v1/wifi` | `wifi_set_handler()` | `SLATE_API_AUTH_SETUP_AP` |
| `DELETE /api/v1/wifi` | `wifi_forget_handler()` | `SLATE_API_AUTH_DEVICE_TOKEN` |

`SLATE_API_AUTH_SETUP_AP` needs no token when `getsockname()` on the request's socket is `192.168.4.1`, and the device token everywhere else; `slate_api` refuses that mode for any other route. `GET /info` is unauthenticated on every interface and reports `network.mode` `ap` while the access point is up and the station is not connected.

The page is `firmware/components/slate_setup/portal/portal.html`, one file with no external references. The component's `CMakeLists.txt` gzips it at build time through `firmware/cmake/gzip.cmake`, which fails the build above 24576 bytes, and links it as `_binary_portal_html_gz_start`/`_end`; `page_handler()` always sends it with `Content-Encoding: gzip`. The page calls `GET /info` and `GET /wifi/scan` on load, never polls after `POST /wifi`, pre-fills the addressing from `/info.network.ipv4.static` only for the configured SSID, opens it when the stored state is `gateway_unreachable` or `address_in_use`, and omits `password` when the SSID is the configured one, the field is shown and empty, and **This network has no password** is not ticked. It sends `"password": ""` for a scanned network whose `auth` is `open`, and for a typed name when **This network has no password** is ticked, the configured SSID included; that checkbox appears only for a typed name, because a scanned network already says whether it is open.

`wifi_set_handler()` reads at most 511 bytes, parses with cJSON and wipes the body buffer at once (a body that does not all arrive is wiped by `slate_api_recv_body()` before the refusal), then validates in this order: `ssid`, `password`, `setup_password`, `admin_pin`, then `validate_ipv4()`. `validate_ipv4()` parses dotted quads strictly (`parse_address()`, four decimal octets, no shorthand), requires a prefix of 8–30 and a host address that is neither the subnet's network nor broadcast address, requires a gateway that is another host on the same subnet, accepts up to `SLATE_IPV4_DNS_MAX` (3) DNS servers, and refuses address, gateway or DNS fields alongside `"mode": "dhcp"`. Writes, after validation: `setup_ap_pass` (set, or erased for `""`), then `slate_wifi_connect()`; if that fails, `setup_ap_pass` is rolled back. Then the admin PIN (`slate_store_admin_pin_set()`/`_clear()`) followed by `slate_store_device_token_reissue()`. Every string in the cJSON tree is zeroed before it is freed, on refusals too. The answer is `202` with `{"ipv4": {"mode": …}, "ssid": …}`, an echo of what was accepted.

`slate_wifi_connect()` stores SSID, passphrase and addressing in one commit (`slate_store_wifi_set()`) and posts `MSG_APPLY`; it does not wait for the outcome, because the browser is dropped when the access point changes channel ([DESIGN.md §9.3](../DESIGN.md#93-post-wifi-cannot-tell-you-whether-it-worked)). `password == NULL` keeps the stored passphrase for the same SSID and means open for another; `""` is always open. `wifi_forget_handler()` calls `slate_wifi_forget()` (`slate_store_wifi_clear()` then `MSG_FORGET`) and answers `{}`; the station drops and the loop raises the access point with `SLATE_WIFI_SETUP_NO_CREDENTIALS`.

The captive-portal redirect is `not_found_handler()` in `slate_api.c`: an unmatched path outside `/api/v1/` that arrived on `192.168.4.1` gets `302` to `http://192.168.4.1/`.

### Captive DNS: `slate_setup_dns.c`

`slate_setup_dns_start()` binds a UDP socket to `192.168.4.1:53`, never `0.0.0.0`, so household DNS on the station is never answered, and starts `dns_task` (task `slate_dns`, stack 3072, priority 4, 500 ms receive timeout). `build_response()` rewrites each query in place: a single-question standard query of class IN and type A gets an authoritative answer of `192.168.4.1` with TTL 10 s, by a compression pointer to the question; any other type (AAAA in particular) gets NOERROR with no answer; responses, non-QUERY opcodes, `QDCOUNT` other than 1, queries over 512 bytes and names with a label length over 63 (including compression pointers) are dropped. Authority and additional sections are discarded and their counts zeroed. `slate_setup_dns_stop()` sets a flag and waits up to 3 s for the task to close its own socket.

### mDNS: `slate_mdns`

`slate_mdns_init()` calls `mdns_init()` from `espressif/mdns` 1.11.3, sets the hostname and the instance name to `slate_store_device_name()`, and adds `_http._tcp` on port 80 with TXT records `model` (`SLATE_API_MODEL_ID`, `waveshare-s3-touch-7`), `name` (the device name), `api` (`/api/v1`) and `fw` (the running app version). `CONFIG_MDNS_PREDEF_NETIF_STA` and `CONFIG_MDNS_PREDEF_NETIF_AP` make it answer on the station and on the setup access point. `slate_mdns_ready()` is true once `mdns_init()` succeeded, even if a later step failed; `slate_ha` uses it before issuing discovery queries.

## Schema

All values are in the NVS namespace `slate` and are read and written through `slate_store` ([dashboard-technical.md](dashboard-technical.md) owns the store).

| Key | Type | Written by | Content |
|---|---|---|---|
| `wifi_ssid` (`SLATE_KEY_WIFI_SSID`) | string | `slate_store_wifi_set()` | station SSID, up to 32 bytes; absent means unconfigured |
| `wifi_pass` | string, private to `slate_store` | `slate_store_wifi_set()` | station passphrase, up to 63 bytes; absent means open. Readable only through `slate_store_wifi_password_get()` |
| `wifi_rev` | u32, private | `slate_store_wifi_set()` | generation counter, incremented in the same commit as every write of the station tuple and copied into the addressing record; survives `DELETE /wifi` |
| `ipv4` | blob, private, `IPV4_RECORD_VERSION` 2 | `slate_store_wifi_set()`, `slate_store_ipv4_set_state()` | `version`, `state`, `prefix`, `dns_count`, `generation`, `address`, `gateway`, `dns[3]` (host byte order). Absent, unreadable or another version reads as DHCP |
| `setup_ap_pass` (`SLATE_KEY_SETUP_AP_PASS`) | string | `POST /wifi` `setup_password`, `provision_setup_ap()` | setup-network WPA2 passphrase, 8–63 bytes; absent means open. Never serialised into an API response |
| `admin_auth` | blob, private | `POST /wifi` `admin_pin` | salted PBKDF2 hash of the administrator PIN ([DESIGN.md §4.3](../DESIGN.md#43-authentication)) |

`slate_ipv4_state_t`, as `slate_ipv4_state_str()` spells it in `/info.network.ipv4.static.state`: `SLATE_IPV4_DHCP` (`dhcp`, nothing stored), `SLATE_IPV4_STATIC_PENDING` (`pending`), `SLATE_IPV4_STATIC_CONFIRMED` (`confirmed`), `SLATE_IPV4_STATIC_GATEWAY_UNREACHABLE` (`gateway_unreachable`), `SLATE_IPV4_STATIC_ADDRESS_IN_USE` (`address_in_use`). `slate_store_wifi_set()` with `ipv4 == NULL` erases the record; `slate_store_wifi_clear()` erases the passphrase, the SSID and the record.

## Interfaces

Public, in `include/`:

- `esp_err_t slate_setup_init(void)`: register the routes and subscribe; call once after `slate_api_init()` and before `slate_wifi_init()`. `ESP_ERR_INVALID_STATE` on a second call.
- `esp_err_t slate_wifi_init(void)`: call once after `slate_store_init()`.
- `esp_err_t slate_wifi_connect(const char *ssid, const char *password, const slate_ipv4_config_t *ipv4)`: store and apply; `ipv4` NULL or `SLATE_IPV4_DHCP` means DHCP, anything else is stored as pending.
- `esp_err_t slate_wifi_forget(void)`.
- `void slate_wifi_status(slate_wifi_status_t *out)`: a locked snapshot of `state`, `connected`, `sta_ssid`, `ip`, `rssi`, `last_error`, `attempts`, `ipv4_static`.
- `const char *slate_wifi_error_str(slate_wifi_error_t)`: `bad_password`, `not_found`, `no_ip`, `auth_timeout`, `gateway_unreachable`, `address_in_use`, or NULL for `SLATE_WIFI_ERR_NONE`. The only place these strings are spelled.
- `const char *slate_wifi_state_str(slate_wifi_state_t)`.
- Events on `SLATE_WIFI_EVENT`: `SLATE_WIFI_EVENT_CONNECTED` and `SLATE_WIFI_EVENT_DISCONNECTED` (data `slate_wifi_status_t`; subscribed by `main.c`, `slate_time`, `slate_ha`, `slate_direct`, `slate_shelly`, `slate_onkyo`, `slate_tuya`), `SLATE_WIFI_EVENT_SETUP_REQUESTED` (data `slate_wifi_setup_reason_t`: `SLATE_WIFI_SETUP_NO_CREDENTIALS`, `SLATE_WIFI_SETUP_CONNECT_FAILED`, `SLATE_WIFI_SETUP_STATION_LOST`) and `SLATE_WIFI_EVENT_SETUP_RELEASED` (no data).
- `esp_err_t slate_mdns_init(void)`, `bool slate_mdns_ready(void)`.

Internal to `slate_setup` (`slate_setup_private.h`): `slate_setup_scan()`, `slate_setup_scan_copy()`, `slate_setup_api_init()`, `slate_setup_dns_start()`, `slate_setup_dns_stop()`, and `slate_setup_selftest()` under `SLATE_SETUP_SELFTEST`.

The routes' bodies, responses and error codes are [`API.md`](../API.md#post-wifi).

## Configuration

These components define no Kconfig options.

| Setting | Default | Read by |
|---|---|---|
| `-DSLATE_SETUP_AP_PASSWORD='"…"'` (CMake, `firmware/main/CMakeLists.txt`) | undefined | `provision_setup_ap()` in `main.c`: at every boot, writes the value to `setup_ap_pass` if it differs; `""` erases it. Never given a default |
| `-DSLATE_SETUP_SELFTEST=1` (CMake, `firmware/components/slate_setup/CMakeLists.txt`) | undefined | compiles `slate_setup_selftest()`, run from `raise_ap()` every time the access point comes up |
| `CONFIG_MDNS_PREDEF_NETIF_STA`, `CONFIG_MDNS_PREDEF_NETIF_AP` (`firmware/sdkconfig.defaults`) | `y` | the mDNS responder: the name answers on both interfaces |
| `CONFIG_LWIP_MAX_SOCKETS` (`firmware/sdkconfig.defaults`) | `20` | lwIP; setup mode needs the HTTP server's sockets plus the DNS responder's |
| `BUDGET=24576` in `slate_setup/CMakeLists.txt` | 24576 bytes | `firmware/cmake/gzip.cmake`: maximum gzipped size of the setup page |

Compile-time constants: in `slate_wifi.c`, `COLD_BOOT_ATTEMPTS` 3, `STATION_LOST_GRACE_US` 5 min, `BACKOFF_MS` {1000, 2000, 4000, 8000, 15000, 30000}, `ASSOC_TIMEOUT_MS` and `DHCP_TIMEOUT_MS` 15000, `TRIAL_MS` 15000, `TRIAL_CONFLICT_TRIES` 3, `TRIAL_TICK_MS` 400, `SETTLE_MS` 500. In `slate_setup.c`, `AP_CHANNEL` 1, `AP_MAX_CLIENTS` 4, `AP_WPA2_MIN_PASSWORD` 8, `RELEASE_RETRY_MS` 1000; in `slate_setup_private.h`, `SLATE_SETUP_SCAN_MAX` 20; in `slate_setup_api.c`, `BODY_MAX` 512; in `slate_setup_dns.c`, `ANSWER_TTL_S` 10.

## Failure modes

### On the panel

`setup_message()` writes the reason line (the banner's last line, the card's line above `Recovery: …`) from `last_error` at the moment the access point is raised or re-raised:

| Screen text | Cause |
|---|---|
| `Wrong password for "<ssid>".` | `bad_password` |
| `"<ssid>" is not in range.` | `not_found`, or the SSID could not be read from NVS |
| `Joined "<ssid>", but the router gave no address.` | `no_ip`: associated, no lease in 15 s (also after a failed static trial whose DHCP fallback got no lease) |
| `"<ssid>" did not answer.` | `auth_timeout`: no association in 15 s, an unmapped disconnect reason, or `esp_wifi_set_config()`/`esp_wifi_connect()` failed |
| `Joined "<ssid>", but its gateway did not answer.` | `gateway_unreachable`, shown only if the DHCP fallback after the trial could not be started (`apply_dhcp()` failed) or there was no interface to prove the address on |
| `The requested address is already in use on "<ssid>".` | `address_in_use`, shown only if `apply_dhcp()` failed after the trial |
| `No network is configured.` | no error, `SLATE_WIFI_SETUP_NO_CREDENTIALS` |
| `"<ssid>" is unavailable; reconnecting automatically.` | no error, `SLATE_WIFI_SETUP_STATION_LOST` |
| `Could not connect to "<ssid>".` | no error, `SLATE_WIFI_SETUP_CONNECT_FAILED` |

A static address that fails its trial and then gets a DHCP lease is a connected panel: no setup card is shown, the screen shows the DHCP address, and the reason is only in `/info.network.last_error`, `/info.network.ipv4.static.state`, the log, and the setup page the next time the access point is up. The page's addressing hint (`it goes back to an automatic one and says which on its screen`) promises more than the firmware does.

The card is redrawn only when `request_setup()` posts: when the reason changes, and after every restart of the station, so a second submission that fails three times while the access point is already up for `SLATE_WIFI_SETUP_CONNECT_FAILED` redraws the card with its own network and error.

The setup page's own texts for these and for every refusal are listed in [setup-user.md](setup-user.md#messages-on-the-setup-page); they come from the `ERRORS`, `STATIC_STATES` and `REFUSALS` tables in `portal.html`.

### API error codes

From `POST /wifi` (`wifi_set_handler()`), all `400` unless noted:

| Code | Cause |
|---|---|
| `empty_body` | `Content-Length` 0 |
| `too_large` (413) | `Content-Length` 512 or more |
| `truncated` | the connection ended before the body was read, or the body had not all arrived 5 s after reading started (`slate_api_recv_body()`, [its time limit](../API.md#refusing-a-request-that-has-a-body)); anyone on the setup AP can send this form, so a client that trickles it holds the HTTP task for 6 s at most |
| `invalid_json` | not a JSON object, or `password`, `setup_password` or `admin_pin` present and neither a string nor `null` |
| `ssid_required` | `ssid` missing, not a string, or empty |
| `ssid_too_long` | `ssid` over 32 bytes |
| `password_too_long` | `password` over 63 bytes |
| `setup_password_too_short` | `setup_password` 1–7 bytes |
| `setup_password_too_long` | `setup_password` over 63 bytes |
| `admin_pin_invalid` | `admin_pin` non-empty and not 4–12 ASCII digits |
| `bad_ipv4` | `ipv4` present and not an object or `null` |
| `bad_ipv4_mode` | `mode` present and not `"dhcp"` or `"static"` |
| `bad_address` | `address` not a string; malformed CIDR; prefix outside 8–30; network or broadcast address; missing with `static`; present with `dhcp` |
| `bad_gateway` | `gateway` not a string; malformed; outside the subnet; its network or broadcast address; equal to the address; missing with `static`; present with `dhcp` |
| `bad_dns` | `dns` not an array, more than 3 entries, an entry not a strict dotted quad, or present with `dhcp` |
| `store_failed` (500) | an NVS write failed: setup password, credentials, admin PIN, or the token reissue after a PIN change |

From `DELETE /wifi`: `store_failed` (500) when `slate_store_wifi_clear()` fails. A request to either route that needs a token and has none gets `slate_api`'s `401` `unauthorized`. `GET /wifi/scan` has no error of its own: a failed rescan answers from the cache, and an allocation failure answers `500` `out_of_memory` ([API.md, Errors](../API.md#errors)).

### Log

Tags `wifi`, `setup`, `setup.api`, `setup.dns`, `mdns`, and `slate` for `main.c`.

The panel is in setup mode and why (WARN, one block per raise):

```
---- setup mode: no credentials are stored ----
---- setup mode: the stored network could not be joined ----
---- setup mode: the network went away and has not come back ----
  join  slate-<mac6>
  open  http://192.168.4.1
  was configured for "<ssid>", last error <code>
  static address <a.b.c.d>/<prefix> via <gateway> — <state>
```

Association failures (WARN, `wifi`): `attempt timed out — auth_timeout`, `attempt timed out — no_ip`, `disconnected, reason <n> — <code>`, `station lost, reason <n> — <code>`, `requesting the setup access point, reason <n>`, `credentials forgotten`. `slate`: `network: down after <n> attempt(s), last_error <code>`.

Static address (ERROR, `wifi`): `the static address did not prove out (<code>) — reverting to DHCP`, `the address is answered by <mac>`, `no interface to prove the static address on`, `applying the static address: <err> — falling back to DHCP`, `returning the station to DHCP: <err>`, `confirming the static address: <err>` (the address works; the next boot trials it again), `marking the static address failed: <err>` (the next attempt retries the same address). WARN: `DNS server <n>: <err>`.

Station driver (ERROR, `wifi`): `reading the station SSID: <err>`, `esp_wifi_set_config: <err>`, `esp_wifi_connect: <err>`, `state machine queue full — dropped message <n>`.

Access point (ERROR, `setup`): `no access point interface — the panel is unreachable until the station connects`, `raising the access point: <err>`, `the access point came up on <addr>, not 192.168.4.1 — the setup page will ask for a token nobody has`, `the stored access point passphrase is shorter than 8 characters — coming up open instead`, `queue full — dropped a request to raise the access point` (or `… to tear it down`). WARN: `returning to station-only mode: <err>` (retried every second), `no DNS server in the lease: <err>`, `no captive portal URI in the lease: <err>`, `no captive DNS responder: <err> — the address is still on the screen`, `setup presentation unavailable: <err>`, `dismissing setup presentation: <err>`, `scan refused: <err>`, `reading scan results: <err>`.

Captive DNS (WARN, `setup.dns`): `cannot listen on 192.168.4.1:53 — errno <n>`, `the responder did not stop; leaving it and its socket alone`.

Setup routes (`setup.api`): ERROR `storing credentials for "<ssid>": <err>`, `storing setup access point security: <err>`, `restoring setup access point security: <err>`, `storing web editor PIN: <err>`, `rotating the internal session credential: <err>`, `forgetting the credentials: <err>`. WARN `refused: <code>`.

mDNS (WARN, `mdns`): `responder unavailable: <err>`, `claiming <name>.local: <err>`, `setting the instance name: <err>`, `advertising _http._tcp: <err>`. `slate` ERROR: `mDNS degraded: <err> — the panel answers at its address only`.

Boot (`slate`, ERROR): `setup access point unavailable: <err> — a panel that cannot join a network will need a cable`, `wifi degraded: <err> — continuing`.

## Tests

No host test covers this feature: nothing in `editor/tests/` or `tools/**/test_*.py` exercises the setup page, the routes or the state machine.

Firmware self-tests:

- **`SLATE_SETUP_SELFTEST`** (`slate_setup_api.c`, `slate_setup_selftest()`), compiled by CI's `firmware (development)` job. Runs each time the access point comes up and sends 22 requests from the panel to its own access point address. It checks that the page, `GET /wifi/scan` and `POST /wifi` need no token on the access point; that `POST /wifi` refuses fifteen malformed bodies with the right code (static addressing without a gateway, with a gateway in another subnet, on the network or broadcast address or equal to the address, bad DNS, DHCP with static fields, non-string password, setup password, PIN, address and gateway, a short setup password, a non-digit PIN); that `GET /status` still answers `401` on the access point and `GET /wifi/scan` answers `401` from `127.0.0.1`; that `GET /info` reports `"mode":"ap"`; that a DNS query for `captive.apple.com` is answered with `192.168.4.1`; and that `/hotspot-detect.html` is redirected to the page. Every `POST` is a refusal, so the test never changes the stored network.
- **`SLATE_STORE_SELFTEST`** (`main.c`), not compiled by CI: the station tuple in `slate_store` — an omitted password is kept for the same SSID and never carried to another, `""` erases it, identical static submissions get distinct generations, and a stale trial verdict is rejected.
- **`SLATE_DISPLAY_SELFTEST`** (`slate_display.c`), compiled by CI: layout of the setup card and the banner (QR present, join row one line high and truncated, rows not overlapping, passphrase printed in full). See [panel-technical.md](panel-technical.md).
- **`SLATE_BRIGHTNESS_SELFTEST`**, compiled by CI: setup outranks the schedule and inactivity. See [brightness-technical.md](brightness-technical.md).

How to build and run them is in the [testing guide](../guides/testing.md#firmware-self-tests). CI only compiles them; none runs without a panel.

Not covered by any test: the `slate_wifi` state machine (attempt counting, backoff, the five-minute rule, the 30 s hold while a client is attached, `abandon_attempt()`), the reason-code mapping, the ARP trial and its revert (verified by hand against a real router), raising and releasing the access point, the scan cache's de-duplication and ordering, the DNS parser's handling of malformed queries, `portal.html`, and `slate_mdns`.

No invariant in [docs/invariants.md](../invariants.md) concerns this feature.

## See also

- [setup-user.md](setup-user.md)
- [DESIGN.md §9](../DESIGN.md#9-first-run-and-the-setup-access-point), [§4.3](../DESIGN.md#43-authentication), [§6.2](../DESIGN.md#62-memory-budget)
- [`API.md`: `GET /info`](../API.md#get-info), [`POST /wifi`](../API.md#post-wifi)
- [panel-technical.md](panel-technical.md) (the setup presentation and the factory-reset hold), [brightness-technical.md](brightness-technical.md), [dashboard-technical.md](dashboard-technical.md) (`slate_store`), [home-assistant-technical.md](home-assistant-technical.md) (mDNS discovery)
