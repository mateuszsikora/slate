"""Slate provisioning and HTTP helpers; no firmware mocks or private harness APIs."""

import hashlib
import json
import logging
import re
import struct
from collections import Counter

from esp32tl.units import ms, seconds

SSID = "slate-test"
PASSWORD = "slate-test-password"
PIN = "1234"
BASE = "/api/v1"

_LOG = logging.getLogger(__name__)


def provision(board, *, pin=None):
    settings = {"wifi_ssid": SSID, "wifi_pass": PASSWORD}
    if pin is not None:
        # slate_store.c: admin_auth_record_t v1, PBKDF2-HMAC-SHA256.
        # This is test-owned, deterministic provisioning, not a production secret.
        salt = bytes(range(16))
        settings["admin_auth"] = b"\x01" + salt + hashlib.pbkdf2_hmac(
            "sha256", pin.encode(), salt, 50000, 32
        )
    board.nvs({"slate": settings})


def start(board, *, pin=None):
    network = board.wifi.access_point(SSID, password=PASSWORD)
    provision(board, pin=pin)
    lease = network.dhcp.next_lease()
    board.power_on()
    board.wait_until(lease, within=seconds(30))
    ready(board, network)
    return network


def ready(board, network):
    board.wait_until(network.accepting(80), within=seconds(30)).close()


def answer(board, exchange):
    return board.wait_until(exchange.response, within=seconds(10))


def login(board, network, *, pin=None):
    response = answer(board, network.http_client.post(
        BASE + "/session", json={} if pin is None else {"pin": pin}
    ))
    assert response.status == 200, response.text
    token = response.json()["token"]
    assert len(token) == 32
    return {"Authorization": f"Bearer {token}"}


def panel_parts(board):
    # Minimal register behavior used by Slate, not complete electrical models.
    bus = board.i2c("panel")
    mode = bus.device(0x24, pointer=0)
    outputs = bus.device(0x38, pointer=0, contents=b"\xff")
    touch = bus.device(0x5D, pointer=2, contents={0x8140: b"911", 0x8047: b"\x41"})
    return mode, outputs, touch


def dashboard(title):
    return {"schema": 1, "theme": "midnight", "home_page": "home",
            "pages": [{"id": "home", "title": title, "tiles": []}]}


def put_config(board, network, headers, document, *, transient=False):
    path = BASE + "/config" + ("?transient=1" if transient else "")
    return answer(board, network.http_client.request("PUT", path, json=document, headers=headers))


def publish(board, network, headers, document, *, transient=False):
    response = put_config(board, network, headers, document, transient=transient)
    assert response.status == 204, response.text


def editor(board, network, headers):
    ws = network.websocket(BASE + "/ws")
    board.wait_until(ws.opened, within=seconds(5))
    authenticated = ws.next_message(text='{"type":"auth_ok"}')
    ws.send_text(json.dumps({"type": "auth", "token": headers["Authorization"].split()[1]}))
    board.wait_until(authenticated, within=seconds(5))
    return ws


def send(ws, message):
    ws.send_text(json.dumps(message))


def next_type(ws, kind):
    return ws.next_message(text=re.compile(r'"type"\s*:\s*"' + re.escape(kind) + '"'))


def messages_of_type(ws, kind):
    messages = [json.loads(message.text) for message in ws.messages if message.text]
    return [message for message in messages if message.get("type") == kind]


def touch_report(board, touch, status, points=b""):
    """Retry a report only if the driver's read/clear race discarded it unread."""
    for attempt in range(1, 6):
        start = len(touch.reads)
        cleared = touch.next_write(register=0x814E)
        touch.set(0x814E, bytes([status]) + points)
        board.wait_until(cleared, within=seconds(1))
        if any(read.register == 0x814E and read.data[0] == status
               for read in touch.reads[start:]):
            return
        if attempt < 5:
            _LOG.warning(
                "GT911 report 0x%02x cleared unread on attempt %d/5; retrying %d/5",
                status, attempt, attempt + 1,
            )
        board.wait(ms(1))
    raise AssertionError("GT911 driver cleared the touch report 5 times unread")


def tap(board, touch, x=90, y=130):
    """One GT911 press and explicit zero-point release, through production I2C.

    No interrupts, address latching or electrical behavior modeled.
    Coordinates are inside the compact tile at grid position (0, 0).
    """
    touch_report(board, touch, 0x81, struct.pack("<BHHHB", 0, x, y, 20, 0))
    board.wait(seconds(0.15))
    touch_report(board, touch, 0x80)
    board.wait(seconds(0.25))


def lamp_state(power="off"):
    return {"resource": "lamp", "kind": "light", "available": True,
            "state": {"power": power}, "capabilities": {"toggle": True}}


def post_state(board, network, headers, state):
    return answer(board, network.http_client.post(BASE + "/direct/state", json=state, headers=headers))


def resources(board, network, headers):
    response = answer(board, network.http_client.get(BASE + "/resources?provider=direct", headers=headers))
    assert response.status == 200, response.text
    return response.json()["resources"]


def setup_lamp(board, *, screen_off_after=0):
    _, outputs, touch = panel_parts(board)
    network = start(board)
    headers = login(board, network)
    document = dashboard("Living room")
    document["settings"] = {"screen_off_after": screen_off_after, "wake_on_touch": True}
    document["pages"][0]["tiles"] = [{"id": "lamp", "type": "light", "pos": [0, 0],
        "size": [1, 1], "label": "Lamp", "binding": {"provider": "direct", "resource": "lamp"}}]
    publish(board, network, headers, document)
    assert post_state(board, network, headers, lamp_state()).status == 202
    ws = editor(board, network, headers)
    attached = board.console.line("provider direct gained an action consumer")
    send(ws, {"type": "provider_attach", "provider": "direct"})
    board.wait_until(attached, within=seconds(3))
    status = answer(board, network.http_client.get(BASE + "/status", headers=headers)).json()
    assert next(p for p in status["providers"] if p["id"] == "direct")["status"] == "online"
    board.wait(seconds(0.3))
    return network, headers, ws, outputs, touch


# slate_ui.c: a 56-row bar, then a 14-pixel margin before the 124-row grid
# cell, so the tile at (0, 0) spans rows 70-193 and only background lies in
# rows 56-69 and 194-205.
TILE_BAND_ROWS = range(60, 200)


def tile_pixels(board):
    """The light tile's state as the byte counts of the full rows around it.

    esp32sim can hand over every frame after an RGB DMA restart rotated along
    its byte stream, by an amount that need not be a whole pixel (#215).
    Background lies four rows deep on both sides of this band, so a rotation
    of up to 6400 bytes trades background bytes for the same background bytes
    and leaves the counts as they were; the bar and its clock stay outside.
    """
    image = board.display.image()
    assert (image.width, image.height) == (800, 480)
    row = image.width * 2
    return Counter(image.rgb565[TILE_BAND_ROWS.start * row:TILE_BAND_ROWS.stop * row])
