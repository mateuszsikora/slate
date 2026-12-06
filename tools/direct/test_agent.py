#!/usr/bin/env python3
"""Unit tests for the External API reference client, against a fake panel."""

import base64
import contextlib
import hashlib
import io
import json
import os
import socket
import struct
import sys
import threading
import time
import unittest
from unittest import mock

if __package__:
    from . import agent
    from .agent import Cover
else:
    import agent
    from agent import Cover


class CoverTest(unittest.TestCase):
    def test_toggle_starts_motion_from_an_idle_position(self) -> None:
        for position, expected in ((0, "opening"), (43, "closing")):
            with self.subTest(position=position):
                cover = Cover()
                cover.position = position

                self.assertTrue(cover.apply("toggle", {}))
                self.assertEqual(cover.motion, expected)

    def test_toggle_stops_motion_in_either_direction(self) -> None:
        for motion in ("opening", "closing"):
            with self.subTest(motion=motion):
                cover = Cover()
                cover.motion = motion

                self.assertTrue(cover.apply("toggle", {}))
                self.assertEqual(cover.motion, "idle")


class FakePanel:
    """The panel's WebSocket and `POST /direct/state` on one loopback port.

    Each WebSocket session plays the next behaviour from `sessions`:
    `"serve"` attaches and stays open, `"close"` attaches and then closes the
    connection, `"busy"` refuses the attach with `provider_busy`, `"reject"`
    answers the token with `auth_invalid`, `"mute"` attaches and then stops
    answering pings, like a panel that has left the network, and `"linger"`
    attaches and closes a second later. Otherwise control pings are answered
    with a pong, as esp_http_server does. The first `drop_publishes`
    publications are cut off without an answer.
    """

    def __init__(self, sessions, drop_publishes=0):
        self.sessions = list(sessions)
        self.drop_publishes = drop_publishes
        self.events = []
        self.opened = 0
        self._lock = threading.Lock()
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = self._server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        self._server.close()

    def record(self, event):
        with self._lock:
            self.events.append(event)

    def _accept(self):
        while True:
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        with conn:
            request = b""
            while b"\r\n\r\n" not in request:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                request += chunk
            head, _, body = request.partition(b"\r\n\r\n")
            headers = dict(
                line.split(b":", 1) for line in head.split(b"\r\n")[1:] if b":" in line
            )
            headers = {k.strip().lower(): v.strip() for k, v in headers.items()}
            if head.startswith(b"POST /api/v1/direct/state"):
                length = int(headers[b"content-length"])
                while len(body) < length:
                    body += conn.recv(4096)
                with self._lock:
                    drop = self.drop_publishes > 0
                    self.drop_publishes -= drop
                if drop:
                    self.record(("publish_dropped",))
                    return
                self.record(("publish", json.loads(body)["state"]))
                conn.sendall(b"HTTP/1.1 202 Accepted\r\nContent-Length: 2\r\n"
                             b"Connection: close\r\n\r\n{}")
                return
            accept = base64.b64encode(hashlib.sha1(
                headers[b"sec-websocket-key"] + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            ).digest())
            conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                         b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
            with self._lock:
                behaviour = self.sessions.pop(0) if self.sessions else "serve"
                self.opened += 1
            self._session(conn, behaviour)

    def _session(self, conn, behaviour):
        attached = False
        pongs = 0
        while True:
            frame = _read_frame(conn)
            if frame is None:
                self.record(("closed_by_agent",))
                return
            opcode, payload = frame
            if opcode == agent.PING:
                self.record(("ping",))
                if behaviour == "mute" and pongs > 0:
                    continue
                _write_frame(conn, agent.PONG, payload)
                pongs += 1
                if attached and behaviour == "close":
                    conn.shutdown(socket.SHUT_RDWR)
                    return
                if attached and behaviour == "linger":
                    threading.Timer(1.0, _shut, args=(conn,)).start()
                continue
            if opcode != agent.TEXT:
                continue
            message = json.loads(payload)
            self.record((message["type"],))
            if message["type"] == "auth":
                answer = "auth_invalid" if behaviour == "reject" else "auth_ok"
                _write_frame(conn, agent.TEXT, json.dumps({"type": answer}).encode())
            elif message["type"] == "provider_attach":
                if behaviour == "busy":
                    _write_frame(conn, agent.TEXT,
                                 b'{"type":"error","error":"provider_busy"}')
                else:
                    attached = True


def _shut(conn):
    with contextlib.suppress(OSError):
        conn.shutdown(socket.SHUT_RDWR)


def _read_exactly(conn, count):
    data = b""
    while len(data) < count:
        chunk = conn.recv(count - len(data))
        if not chunk:
            return None
        data += chunk
    return data


def _read_frame(conn):
    try:
        head = _read_exactly(conn, 2)
        if head is None:
            return None
        length = head[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", _read_exactly(conn, 2))[0]
        mask = _read_exactly(conn, 4)
        data = _read_exactly(conn, length) if length else b""
    except OSError:
        return None
    return head[0] & 0x0F, bytes(b ^ mask[i % 4] for i, b in enumerate(data))


def _write_frame(conn, opcode, payload):
    conn.sendall(struct.pack("!BB", 0x80 | opcode, len(payload)) + payload)


class AgentSessionTest(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(contextlib.redirect_stdout(self.output))
        stack.enter_context(contextlib.redirect_stderr(self.output))
        self.stack = stack

    def panel(self, *sessions, drop_publishes=0):
        panel = FakePanel(sessions, drop_publishes)
        self.addCleanup(panel.close)
        return panel

    def serve(self, panel):
        agent.serve("127.0.0.1", panel.port, f"http://127.0.0.1:{panel.port}", "key",
                    agent.Light(), fail=False)

    def kinds(self, panel):
        return [event[0] for event in panel.events]

    def test_publishes_only_once_the_attachment_is_taken(self):
        panel = self.panel("close")
        self.serve(panel)
        kinds = self.kinds(panel)
        self.assertEqual(kinds[:3], ["auth", "provider_attach", "ping"])
        self.assertIn("publish", kinds)
        self.assertEqual(panel.events[kinds.index("publish")][1]["power"], "on")
        self.assertIn("connection lost", self.output.getvalue())

    def test_first_snapshot_that_does_not_arrive_is_published_again(self):
        # No action can come to publish it instead: the tile refuses taps
        # until it has a state.
        panel = self.panel("linger", drop_publishes=2)
        with mock.patch.object(agent, "PUBLISH_RETRY_S", 0.1):
            self.serve(panel)
        kinds = self.kinds(panel)
        self.assertEqual(kinds.count("publish_dropped"), 2)
        self.assertEqual(kinds.count("publish"), 1)
        self.assertGreater(kinds.index("publish"), kinds.index("publish_dropped"))

    def test_refused_attachment_publishes_nothing(self):
        panel = self.panel("busy")
        with self.assertRaises(agent.Busy):
            self.serve(panel)
        time.sleep(0.2)
        self.assertNotIn("publish", self.kinds(panel))

    def test_rejected_key_is_fatal(self):
        panel = self.panel("reject")
        with self.assertRaises(agent.Fatal):
            self.serve(panel)

    def test_silence_is_pinged_and_an_unanswered_ping_ends_the_session(self):
        panel = self.panel("mute")
        started = time.monotonic()
        with mock.patch.object(agent, "KEEPALIVE_S", 0.2), \
                mock.patch.object(agent, "PONG_TIMEOUT_S", 0.3):
            self.serve(panel)
        self.assertLess(time.monotonic() - started, 5)
        self.assertGreaterEqual(self.kinds(panel).count("ping"), 2)
        self.assertIn("did not answer a ping", self.output.getvalue())


class AgentMainTest(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(contextlib.redirect_stdout(self.output))
        stack.enter_context(contextlib.redirect_stderr(self.output))
        self.stack = stack
        self.stack.enter_context(mock.patch.dict(os.environ, {"SLATE_API_KEY": "key"}))

    def main(self, port, *, sleeps_before_stop=None, pause_for=0.0):
        """Run main(); with `sleeps_before_stop`, Ctrl-C arrives at that reconnect pause.

        Reconnect pauses are recorded rather than waited; each one really
        sleeps `pause_for` seconds instead.
        """
        pauses = []
        real_sleep = time.sleep

        def sleep(seconds):
            pauses.append(seconds)
            if sleeps_before_stop is not None and len(pauses) >= sleeps_before_stop:
                raise KeyboardInterrupt
            real_sleep(pause_for)

        with mock.patch.object(sys, "argv", ["agent.py", f"127.0.0.1:{port}"]), \
                mock.patch.object(agent.time, "sleep", sleep):
            return agent.main(), pauses

    def panel(self, *sessions):
        panel = FakePanel(sessions)
        self.addCleanup(panel.close)
        return panel

    def test_nothing_listening_is_an_error_without_a_traceback(self):
        unused = socket.create_server(("127.0.0.1", 0))
        port = unused.getsockname()[1]
        unused.close()
        code, pauses = self.main(port)
        self.assertEqual((code, pauses), (1, []))
        self.assertIn("cannot reach", self.output.getvalue())
        self.assertNotIn("Traceback", self.output.getvalue())

    def test_busy_on_the_first_connection_is_an_error(self):
        code, _ = self.main(self.panel("busy").port)
        self.assertEqual(code, 1)

    def test_rejected_key_is_an_error(self):
        code, _ = self.main(self.panel("reject").port)
        self.assertEqual(code, 1)

    def test_busy_after_a_drop_is_waited_out(self):
        # The agent's own previous session can still hold the attachment.
        panel = self.panel("close", "busy", "busy", "close")
        code, pauses = self.main(panel.port, sleeps_before_stop=4)
        self.assertEqual(code, 0)
        self.assertEqual(panel.opened, 4)
        # Short sessions do not reset the pause, so it keeps doubling.
        self.assertEqual(pauses, [1.0, 2.0, 4.0, 8.0])

    def test_busy_that_outlasts_the_keepalive_is_an_error(self):
        # Not the agent's own old session: something else holds the attachment.
        panel = self.panel("close", *["busy"] * 20)
        with mock.patch.object(agent, "BUSY_GIVE_UP_S", 0.2):
            code, pauses = self.main(panel.port, pause_for=0.05)
        self.assertEqual(code, 1)
        self.assertIn("still refused after", self.output.getvalue())
        self.assertLess(panel.opened, 20)


if __name__ == "__main__":
    unittest.main()
