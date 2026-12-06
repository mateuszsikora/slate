#!/usr/bin/env python3
"""Answer a Slate panel's semantic actions through the External API.

DESIGN.md §4.2 (the WebSocket), §5.2 (normalized state), §5.3 (semantic actions
and optimistic updates), §5.4 (the `direct` provider behind External API).

    SLATE_API_KEY=... tools/direct/agent.py <host> [--fail]

This is the reference consumer and the other half of `publish.sh`: it attaches
to the External API provider, receives the `action` frames a tap produces, applies
them to a small in-memory model of one light, answers with `action_result`, and
publishes the resulting §5.2 snapshot back over HTTP. It can model either a
light or a cover, including the cover's mid-travel `stop` path. That last step
is the one worth watching, because §5.3 makes it load-bearing — an `action_result` with
`success: true` acknowledges delivery and nothing more, and it is the matching
state snapshot that confirms the tile. A consumer that answered and never
published would leave every tap reverting after three seconds.

`--fail` answers every action with `success: false` instead, which is the other
documented outcome: §5.3 reverts immediately rather than waiting out the
timeout, and the tile shows a brief error.

It publishes its model once as soon as the panel has taken the attachment,
because the panel refuses a tap on a tile that has no state yet: without that
first snapshot no action would ever arrive. It does not publish before then, so
an agent turned away with `provider_busy` leaves the tile to the client that
holds it.

The panel sends an External API session nothing between actions, so after 20
seconds of silence the agent sends an RFC 6455 control ping, which the panel's
HTTP server answers with a pong. No pong within 10 seconds means the connection
is gone even if the socket has not noticed. When a connection it had drops, it
reconnects with a growing pause; a panel it cannot reach at all on the first try
is an error.

Standard library only, deliberately. A dependency on a WebSocket package would
make the reference client for a public contract (ADR-4) something a reader has
to install before they can see the contract work, and RFC 6455's client side is
about eighty lines for frames this small.

What this is not: a broker, a bridge or a daemon to run in production. §5.4 is
explicit that External API is the smallest useful interoperability path —
a script, a Node-RED flow or a test fixture. This file is the shape such a thing
takes, not a component of the system.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import select
import socket
import struct
import sys
import time
import urllib.error
import urllib.request

TEXT, CLOSE, PING, PONG = 0x1, 0x8, 0x9, 0xA

# Seconds of silence before the agent pings, how long a ping may go unanswered,
# the longest pause between reconnect attempts, and how long a session has to
# last for the next reconnect to start from the shortest pause again.
KEEPALIVE_S = 20.0
PONG_TIMEOUT_S = 10.0
RECONNECT_MAX_S = 30.0
STEADY_SESSION_S = 30.0
# How long `provider_busy` may go on after a drop before the agent concludes
# that another client, not its own old session, holds the attachment. Well past
# the ~25 s the panel's TCP keep-alive takes to release a dead session.
BUSY_GIVE_UP_S = 60.0
# The first pause before the first snapshot is published again when it did not
# reach the panel, doubling up to KEEPALIVE_S.
PUBLISH_RETRY_S = 2.0


class WebSocket:
    """The client half of RFC 6455, for one text frame at a time."""

    def __init__(self, host: str, port: int, path: str, timeout: float = 30.0) -> None:
        self._sock = socket.create_connection((host, port), timeout=10.0)
        self._sock.settimeout(timeout)
        self._buffer = b""

        key = base64.b64encode(secrets.token_bytes(16)).decode()
        self._sock.sendall(
            (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                f"Sec-WebSocket-Key: {key}\r\n\r\n"
            ).encode()
        )

        header = b""
        while b"\r\n\r\n" not in header:
            chunk = self._sock.recv(1)
            if not chunk:
                raise ConnectionError("the panel closed the connection during the upgrade")
            header += chunk
        status_line = header.split(b"\r\n", 1)[0]
        if b" 101 " not in status_line:
            raise ConnectionError("upgrade refused: %r" % status_line)

    def send(self, text: str, opcode: int = TEXT, payload: bytes | None = None) -> None:
        payload = text.encode() if payload is None else payload
        if len(payload) > 0xFFFF:
            raise ValueError("frame too large for this client")
        # Clients must mask; servers must not (RFC 6455 §5.3).
        mask = secrets.token_bytes(4)
        if len(payload) < 126:
            header = struct.pack("!BB", 0x80 | opcode, 0x80 | len(payload))
        else:
            header = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, len(payload))
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        self._sock.sendall(header + mask + masked)

    def ping(self) -> None:
        """A control ping; the panel's HTTP server answers it with a pong."""
        self.send("", opcode=PING, payload=b"")

    def pong(self, payload: bytes) -> None:
        """RFC 6455 §5.5.3: a pong carries the ping's payload back, unchanged."""
        self.send("", opcode=PONG, payload=payload)

    def wait(self, seconds: float) -> bool:
        """Whether a frame has started arriving within `seconds`."""
        if self._buffer:
            return True
        readable, _, _ = select.select([self._sock], [], [], seconds)
        return bool(readable)

    def _read(self, count: int) -> bytes:
        while len(self._buffer) < count:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("the panel closed the connection")
            self._buffer += chunk
        taken, self._buffer = self._buffer[:count], self._buffer[count:]
        return taken

    def receive(self) -> tuple[int, bytes]:
        first, second = struct.unpack("!BB", self._read(2))
        # Checked before the payload is read, not after: a masked server frame
        # means the stream is not what this client thinks it is, and reading a
        # length from it first is trusting the same bytes twice.
        if second & 0x80:  # A server frame is never masked (RFC 6455 §5.1).
            raise ConnectionError("the panel sent a masked frame")
        opcode = first & 0x0F
        length = second & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", self._read(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", self._read(8))
        return opcode, self._read(length)

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


class Light:
    """One resource, in §5.2's vocabulary rather than in any upstream system's."""

    def __init__(self, resource: str = "living-room") -> None:
        self.resource = resource
        self.on = True
        self.brightness = 62
        self.color_temperature = 3200

    def apply(self, action: str, params: dict) -> bool:
        """Carry out a semantic action. False is a refusal this client owns."""
        if action == "toggle":
            self.on = not self.on
        elif action == "set_power":
            value = params.get("value")
            if not isinstance(value, bool):
                return False
            self.on = value
        elif action == "set_brightness":
            value = params.get("value")
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0 <= value <= 100
            ):
                return False
            self.brightness = int(value)
            self.on = self.brightness > 0
        elif action == "set_color_temperature":
            value = params.get("value")
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 2200 <= value <= 6500
            ):
                return False
            self.color_temperature = int(value)
        else:
            return False
        return True

    def snapshot(self) -> dict:
        return {
            "resource": self.resource,
            "kind": "light",
            "name": "Living room",
            "available": True,
            "state": {
                "power": "on" if self.on else "off",
                "brightness": self.brightness,
                "color_temperature": self.color_temperature,
            },
            "capabilities": {
                "toggle": True,
                "set_power": True,
                "set_brightness": {"min": 0, "max": 100},
                "set_color_temperature": {"min": 2200, "max": 6500},
            },
        }


class Cover:
    """One position-reporting cover with explicit opening/closing motion."""

    def __init__(self, resource: str = "living-room-blind") -> None:
        self.resource = resource
        self.position = 43
        self.motion = "idle"

    def apply(self, action: str, params: dict) -> bool:
        if params:
            return False
        if action == "toggle":
            if self.motion != "idle":
                self.motion = "idle"
            else:
                self.motion = "closing" if self.position > 0 else "opening"
        elif action == "open":
            self.motion = "opening"
        elif action == "stop":
            self.motion = "idle"
        elif action == "close":
            self.motion = "closing"
        else:
            return False
        return True

    def snapshot(self) -> dict:
        return {
            "resource": self.resource,
            "kind": "cover",
            "name": "Living room blind",
            "available": True,
            "state": {"position": self.position, "motion": self.motion},
            "capabilities": {
                "toggle": True,
                "open": True,
                "stop": True,
                "close": True,
            },
        }


def publish(base: str, token: str, snapshot: dict) -> bool:
    """§5.3's confirmation: the state update, not the acknowledgement.

    True when the panel answered, accepting the snapshot or refusing it; False
    when the request never reached it, which is the case worth retrying.
    """
    request = urllib.request.Request(
        f"{base}/api/v1/direct/state",
        data=json.dumps(snapshot).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            print(f"  published: HTTP {response.status} {response.read().decode().strip()}")
    except urllib.error.HTTPError as error:
        print(f"  publish refused: HTTP {error.code} {error.read().decode().strip()}", file=sys.stderr)
    except (urllib.error.URLError, OSError) as error:
        # Not worth dying for: the caller publishes again.
        reason = getattr(error, "reason", error)
        print(f"  publish failed: {reason}", file=sys.stderr)
        return False
    return True


class Fatal(Exception):
    """An answer from the panel that reconnecting would only repeat."""


class Busy(Exception):
    """`provider_busy`: another session holds the attachment.

    Fatal on the first connection, where it means another client is running.
    After a drop it is usually this agent's own previous session, which the
    panel releases once TCP keep-alive declares it dead (about 25 s), so it is
    worth waiting out.
    """


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("host", help="192.168.1.42, slate-a1b2c3.local or http://…")
    parser.add_argument(
        "--fail",
        action="store_true",
        help="answer every action with success:false — §5.3's immediate revert",
    )
    parser.add_argument("--resource", default="living-room")
    parser.add_argument(
        "--kind",
        choices=("light", "cover"),
        default="light",
        help="normalized resource model to serve (default: light)",
    )
    args = parser.parse_args()

    token = os.environ.get("SLATE_API_KEY") or os.environ.get("SLATE_TOKEN")
    if not token:
        print("set SLATE_API_KEY to a named External API key", file=sys.stderr)
        return 2

    host = args.host.removeprefix("http://").removeprefix("https://").rstrip("/")
    hostname, _, port = host.partition(":")
    base = f"http://{host}"
    model = Light(args.resource) if args.kind == "light" else Cover(args.resource)

    accepted_once = False
    busy_since: float | None = None
    pause = 1.0
    try:
        while True:
            started = time.monotonic()
            try:
                serve(hostname, int(port or 80), base, token, model, args.fail)
                accepted_once = True
                busy_since = None
                # Start again from the shortest pause only after a session that
                # held: a panel that accepts and closes at once is not one to
                # reconnect to every second.
                if time.monotonic() - started >= STEADY_SESSION_S:
                    pause = 1.0
            except Fatal as error:
                print(error, file=sys.stderr)
                return 1
            except Busy as error:
                print(error, file=sys.stderr)
                if not accepted_once:
                    return 1
                if busy_since is None:
                    busy_since = started
                elif time.monotonic() - busy_since >= BUSY_GIVE_UP_S:
                    print(f"still refused after {BUSY_GIVE_UP_S:.0f} s: another client holds "
                          "the attachment", file=sys.stderr)
                    return 1
            except OSError as error:
                # A refused or timed-out connect, an unknown name, a refused
                # upgrade: all of them OSError. Fatal until the panel has accepted
                # this agent once, because then it is a wrong address or a panel
                # that is off; afterwards it is the network, and it comes back.
                print(f"cannot reach {host}: {error}", file=sys.stderr)
                if not accepted_once:
                    return 1
            print(f"reconnecting in {pause:.0f} s")
            time.sleep(pause)
            pause = min(pause * 2, RECONNECT_MAX_S)
    except KeyboardInterrupt:
        return 0


def serve(hostname: str, port: int, base: str, token: str, model, fail: bool) -> None:
    """
    One WebSocket session. Returns when a session the panel accepted ends;
    raises OSError when it ends before that, Busy on `provider_busy` and Fatal
    on a rejected key.
    """
    ws = WebSocket(hostname, port, "/api/v1/ws")
    authenticated = False
    attached = False
    ping_sent: float | None = None  # when the unanswered ping went out
    last_frame = time.monotonic()
    # While the first snapshot has not reached the panel, when to try again.
    # The tile refuses taps until it has a state, so no action would ever come
    # along to publish it instead.
    retry_at: float | None = None
    retry_pause = PUBLISH_RETRY_S
    try:
        ws.send(json.dumps({"type": "auth", "token": token}))
        while True:
            now = time.monotonic()
            # Checked before anything else is read, so a stream of other frames
            # cannot stretch it, but only when nothing is waiting: a pong that
            # arrived while the agent was busy still counts.
            if (ping_sent is not None and now - ping_sent >= PONG_TIMEOUT_S
                    and not ws.wait(0)):
                # A send into a connection nobody is at the end of succeeds for
                # minutes; the missing pong is what says so in seconds.
                raise ConnectionError(
                    f"the panel did not answer a ping within {PONG_TIMEOUT_S:.0f} s"
                )
            if ping_sent is not None:
                due = ping_sent + PONG_TIMEOUT_S
            else:
                due = last_frame + KEEPALIVE_S
            if retry_at is not None:
                due = min(due, retry_at)
            if not ws.wait(max(0.0, due - now)):
                now = time.monotonic()
                if retry_at is not None and now >= retry_at:
                    if publish(base, token, model.snapshot()):
                        retry_at = None
                    else:
                        retry_pause = min(retry_pause * 2, KEEPALIVE_S)
                        retry_at = time.monotonic() + retry_pause
                elif ping_sent is None and now - last_frame >= KEEPALIVE_S:
                    ws.ping()
                    ping_sent = now
                continue
            opcode, payload = ws.receive()
            last_frame = time.monotonic()
            if opcode == PONG:
                ping_sent = None
                if authenticated and not attached:
                    # The ping went out right behind provider_attach, and the
                    # panel handles one session's frames in order: a refusal
                    # would have arrived before this pong. Only now is the
                    # attachment this agent's, and the tile its to publish.
                    attached = True
                    if not publish(base, token, model.snapshot()):
                        retry_at = time.monotonic() + retry_pause
                continue
            if opcode == PING:
                # §4.2 keeps control ping/pong as a transport mechanism with no
                # application meaning — which is exactly why it is answered here
                # rather than ignored, and why this client's keep-alive uses it
                # rather than the application-level JSON `ping`.
                ws.pong(payload)
                continue
            if opcode == CLOSE:
                code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 0
                raise ConnectionError(f"panel closed the connection ({code})")
            if opcode != TEXT:
                continue

            frame = json.loads(payload)
            kind = frame.get("type")

            if kind == "auth_invalid":
                raise Fatal("the panel rejected the token")
            if kind == "auth_ok":
                authenticated = True
                # §5.4: one consumer at a time, so two processes cannot both
                # operate the same light. A second attachment gets provider_busy.
                ws.send(json.dumps({"type": "provider_attach", "provider": "direct"}))
                print("authenticated; attaching to External API")
                # The pong to this ping is the panel's answer to the attach. The
                # first snapshot follows it, because the panel refuses a tap on
                # a tile with no state and nothing would ever be sent here.
                ws.ping()
                ping_sent = time.monotonic()
                continue
            if kind == "error":
                if frame.get("error") == "provider_busy":
                    raise Busy("panel refused: provider_busy (another client is attached)")
                print(f"panel refused: {frame.get('error')}", file=sys.stderr)
                continue
            if kind == "status":
                # There is no `attached` frame in §4.2, and this is why one is
                # not needed: attaching moves the provider from `degraded` to
                # `online`, which is the fact a consumer was asking about.
                print(f"status: providers={frame.get('providers')} heap={frame.get('heap_free')}")
                continue
            if kind == "log":
                print(f"  [{frame.get('level')}] {frame.get('msg')}")
                continue
            if kind != "action":
                continue

            action = frame.get("action", "")
            params = frame.get("params") or {}
            identifier = frame.get("id")
            print(f"action {identifier}: {action} {params} on {frame.get('resource')}")

            if fail:
                ws.send(
                    json.dumps(
                        {
                            "type": "action_result",
                            "id": identifier,
                            "success": False,
                            "error": "refused_by_agent",
                        }
                    )
                )
                print("  answered success:false — the tile reverts immediately (§5.3)")
                continue

            applied = model.apply(action, params)
            ws.send(
                json.dumps(
                    {
                        "type": "action_result",
                        "id": identifier,
                        "success": applied,
                        **({} if applied else {"error": "unsupported_action"}),
                    }
                )
            )
            if applied:
                # The acknowledgement above says only that the request was
                # taken. This is what confirms the tile (§5.3).
                if publish(base, token, model.snapshot()):
                    retry_at = None
    except OSError as error:
        if not authenticated:
            raise
        print(f"connection lost: {error}", file=sys.stderr)
    finally:
        ws.close()


if __name__ == "__main__":
    sys.exit(main())
