# External API (`direct`)

The External API lets your own script, Node-RED flow or local service feed tiles on the panel. Your program sends the panel the current state of each thing it knows about, such as a lamp, a blind or a temperature reading. If you want the tiles to be controllable, it also keeps a connection open, receives the taps people make on those tiles, and carries them out. The panel never fetches anything from your program: it shows what was last sent to it. The provider id in a dashboard is `direct`; the editor calls it **External API**. The repository includes a reference client in `tools/direct/`: `publish.sh` sends state and `agent.py` answers taps.

## Prepare the panel

1. In the editor, open **Integrations** and, under **External API**, create a key with a name you will recognise, such as `Node-RED downstairs`. The editor shows the key once. Copy it then, because the panel keeps only a hash of it. A panel holds at most four keys. The dialog itself is described in [the editor's user document](editor-user.md).
2. Make the key available to the reference client as an environment variable: `export SLATE_API_KEY='<the key>'`.
3. Bind a tile to provider `direct` and a resource id of your choosing, for example `living-room`, and publish the dashboard. An id is any string of up to 63 characters ([Bindings](../CONFIGURATION.md#bindings)). The panel accepts state only for ids that the published dashboard binds, so do this first.

A key can only publish state and receive actions. It cannot change the dashboard, the settings or the firmware. Revoking a key in the editor closes the action connection of every client that is using an External API key. A running `agent.py` reconnects; with a key that still exists it carries on, and with the revoked one the panel rejects it and it exits.

## Publish state

Each publication is the complete current state of one resource. It replaces the previous state in full and must be smaller than 768 bytes. The format is in [the API reference](../API.md#the-direct-provider). Publish whenever something changes. Nothing on the panel expires: a value stays on screen as current until you publish a new one (see [What the panel shows](#what-the-panel-shows)).

With the reference script:

```bash
SLATE_API_KEY=... tools/direct/publish.sh <host> [snapshot.json]
```

- `host` is an address, a name or a full URL: `192.168.1.42`, `slate-a1b2c3.local`, `http://192.168.1.42`. Without a scheme the script uses `http://`.
- `snapshot.json` is a file holding one snapshot without `provider`. Pass `-` to read the snapshot from standard input instead. If you leave it out, the script sends a built-in example: a light called `living-room`, named `Living room`, in area `Downstairs`, switched on at brightness 62, which can be toggled, switched and dimmed.
- The key comes from `SLATE_API_KEY`. If that is unset, the script uses `SLATE_TOKEN`, a device session credential kept for older scripts ([authentication](../API.md#base-and-authentication)). The script passes the key to `curl` through standard input, so it does not appear in the process list.
- The connection times out after 5 seconds and the whole request after 15.

The script prints one line, `HTTP <status> <body>`, and exits with 0 only for `202`:

| Output | Meaning |
|---|---|
| `HTTP 202 {"resource":"living-room"}` | Accepted. The tile updates within a moment. |
| `HTTP 404 {"error":"resource_not_bound"}` | The published dashboard binds no `direct` tile to that id. This is not a typo in the URL and not a permission problem: bind the id first, then publish the state again. |
| `HTTP 409 {"error":"kind_mismatch"}` | The tile bound to that id is a different kind of component, for example a light tile receiving a sensor. |
| `HTTP 400 {"error":"invalid_state"}` | A required field is missing, or a value has the wrong type or is out of range. |
| `HTTP 400 {"error":"invalid_json"}` | The body is not a JSON object. |
| `HTTP 400 {"error":"empty_body"}`, `HTTP 400 {"error":"truncated"}` | No body arrived, or the body arrived incomplete. |
| `HTTP 413 {"error":"too_large"}` | The snapshot is 768 bytes or more. |
| `HTTP 401 {"error":"unauthorized"}` | The key is wrong or has been revoked. |

None of these refusals changes what the tile shows. The script also prints `set SLATE_API_KEY to a named External API key` and exits with 2 when neither variable is set, and `no snapshot at <path>` with exit status 1 when the file does not exist. If the panel cannot be reached, the script prints nothing and exits with `curl`'s exit status, for example 7 when the connection is refused or 28 on a timeout. Called with no arguments or more than two, it prints its usage and exits with 2.

Your own program makes the same request. [The API reference](../API.md#the-direct-provider) has the request, and a ready-to-copy `curl` command is under **Publish a light resource** in the editor's External API card.

## Answer taps

A tile fed by `direct` acts on a tap only while a client is attached to receive actions. Only one client can be attached at a time.

```bash
SLATE_API_KEY=... tools/direct/agent.py <host> [--kind light|cover] [--resource ID] [--fail]
```

| Option | Default | Effect |
|---|---|---|
| `host` | (required) | `192.168.1.42`, `slate-a1b2c3.local`, `192.168.1.42:8080` or `http://…`. It always connects over plain HTTP, on port 80 unless you give one. |
| `--kind` | `light` | The resource it simulates: `light` or `cover`. |
| `--resource` | `living-room` | The resource id it answers for and publishes to, for either kind. |
| `--fail` | off | Refuse every action, so you can see what a failure looks like on the panel. |

The key comes from `SLATE_API_KEY`, and from `SLATE_TOKEN` if that is unset, just as for `publish.sh`.

`agent.py` keeps an in-memory model of one resource. When an action arrives, it applies the action to the model, answers the panel, and publishes the model's new state through the same endpoint as `publish.sh`. The light starts on, at brightness 62 and colour temperature 3200 K. It accepts `toggle`, `set_power`, `set_brightness` from 0 to 100 (0 switches it off) and `set_color_temperature` from 2200 to 6500. The cover starts at position 43, not moving. It accepts `toggle`, `open`, `stop` and `close`. Only its reported motion changes; its position stays at 43. It refuses any other action and does not publish after a refusal.

A tile with no state yet cannot be tapped, so the agent publishes its model's state as soon as the panel has taken the attachment, and again after every action it carries out. You do not need to run `publish.sh` first. An agent the panel turns away because another client is attached publishes nothing, so it does not overwrite the state that client published.

While it runs, the agent prints:

| Output | Meaning |
|---|---|
| `authenticated; attaching to External API` | The panel accepted the key, and the agent has asked to receive actions. The panel does not confirm the attachment. The agent then publishes its model's state. |
| `action 42: toggle {} on living-room` | An action arrived: its id, its name, its parameters and its resource. |
| `  published: HTTP 202 {"resource":"living-room"}` | The new state was accepted, which confirms the tap on the panel. |
| `  publish refused: HTTP <status> <body>` | The new state was refused. The bodies are the ones in the `publish.sh` table. |
| `  publish failed: <reason>` | The publication did not reach the panel. The agent keeps running. If it was the first one, the tile still has no state and cannot be tapped, so the agent tries again after 2 seconds, doubling the pause up to 20 seconds, until one arrives; otherwise it publishes again after the next action. |
| `  answered success:false — the tile reverts immediately (§5.3)` | `--fail` refused the action. |
| `panel refused: provider_busy (another client is attached)` | Another client is already attached. On the first connection the agent exits with 1. After a dropped connection it can be the agent's own previous connection, which the panel lets go within about 25 seconds, so the agent prints `reconnecting in <n> s` and tries again. If the refusals go on for 60 seconds, another client holds the attachment: the agent prints `still refused after 60 s: another client holds the attachment` and exits with 1. |
| `the panel rejected the token` | The key is wrong or has been revoked. Exits with 1. |
| `connection lost: <reason>`, then `reconnecting in <n> s` | A connection the panel had accepted ended, for example because the panel restarted, lost Wi-Fi, or a key was revoked. The agent reconnects after 1 second, doubling the pause after each attempt up to 30 seconds; a connection that lasted at least 30 seconds starts the pause at 1 second again. |
| `cannot reach <host>: <reason>` | Connecting failed. On the first connection the agent exits with 1, because the address is wrong or the panel is off; after it has been connected once it prints `reconnecting in <n> s` and tries again. |
| `set SLATE_API_KEY to a named External API key` | Neither variable is set. Exits with 2. |

The agent exits with 0 when you press Ctrl-C. When nothing has arrived for 20 seconds it sends the panel a WebSocket ping, which the panel answers. No answer within 10 seconds ends the connection with `connection lost: the panel did not answer a ping within 10 s`, so a panel that left the network without closing the connection is noticed within half a minute and the agent reconnects. Problems (`publish refused`, `publish failed`, `panel refused`, `connection lost`, `cannot reach`) go to standard error, everything else to standard output. If you started it with `SLATE_TOKEN`, it also prints the panel's `status:` heartbeats and its log lines.

To write your own client, follow [the WebSocket section](../API.md#websocket) and step 3 of [the direct provider](../API.md#the-direct-provider). Answering an action only acknowledges it: the tap is confirmed when your program publishes the resource's new state. An action that asks for the state you last published, such as stopping a cover you published as `idle`, is confirmed by the answer alone, because nothing new will be published.

## What the panel shows

| Situation | On the panel |
|---|---|
| The tile's id has never been published since the panel started | A placeholder naming the binding, such as `direct:living-room`, in place of the tile's content. |
| The first publication was the wrong kind | The placeholder adds a second line, such as `Expected light, got sensor`. |
| State was published | The tile shows it. |
| Your program stops publishing but stays attached, or never attaches | Every tile keeps its last published value, at full brightness, for as long as the panel stays on the network. Nothing expires on its own. To show that something is unreachable, publish it with `available` set to `false`: the tile is then dimmed, a sensor shows `-` in place of its value, and taps on it do nothing. |
| No client is attached to receive actions | The provider is `degraded`. When `direct` tiles are bound and no other provider is reporting a problem, the status bar reads `DIRECT DEGRADED`. Published values stay current. A tap fails at once: the tile shows a brief warning outline and keeps its value. |
| A client is attached | The provider is `online`. A tap shows the new value immediately, with a pulse, until your program publishes. |
| The client answers but publishes nothing within 3 seconds | The tile returns to its last published value and shows a brief warning outline. This applies to an action that asks for a change. One that asks for the state already published (a `stop` on an `idle` cover, `set_power` to the published power) is confirmed by the answer, and the tile settles at once. |
| The client refuses the action | The tile returns to its last published value immediately, with a brief warning outline. |
| The panel loses Wi-Fi | The provider is `offline`, the status bar reads `DIRECT OFFLINE`, every `direct` tile is dimmed, sensors show `-` in place of their values, and pending taps fail at once. The attached client's connection ends with the outage. When Wi-Fi returns, the tiles are current again and the provider is `degraded` until a client reconnects and attaches; `agent.py` does that by itself. |
| The panel restarts | It holds no `direct` state after a restart. Every `direct` tile shows its placeholder until your program publishes again, and any attached client has to reconnect. |
| You publish a new dashboard that keeps a binding | That tile keeps the value it had. |

The editor's External API card shows the same provider status (`online`, `degraded` or `offline`). Until something has published, the resource picker reads `No supported External API resources were found.` Once resources have published but none fits the tile's kind, the chosen area or the search, it reads `No External API resources have published state yet. Type an ID above, publish the dashboard, then send that resource to the panel.` How each component draws these states is in [the dashboard's user document](dashboard-user.md).

## See also

- [How the External API works](direct-technical.md), for whoever changes it.
- [The direct provider in the API reference](../API.md#the-direct-provider): the requests, the action frames and the keys.
- [Providers](providers-user.md): what every provider has in common.
- [DESIGN.md §5.4](../DESIGN.md#54-external-api-direct-provider): why the External API works this way.
