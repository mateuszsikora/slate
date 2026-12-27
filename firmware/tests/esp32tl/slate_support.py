"""Slate provisioning and HTTP helpers; no firmware mocks or private harness APIs."""

import hashlib
import json
import logging
import re
import struct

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


def open_request(board, network, method, path, length, *, sent="", headers=None):
    """Send a request that declares a body of `length` bytes, with only `sent` of that body."""
    connection = network.connect(80)
    board.wait_until(connection.established, within=seconds(2))
    head = f"{method} {BASE}{path} HTTP/1.1\r\nHost: slate\r\nContent-Length: {length}\r\n"
    head += "".join(f"{name}: {value}\r\n" for name, value in (headers or {}).items())
    connection.write(f"{head}\r\n{sent}")
    return connection


def trickle(board, connection, *, every, count):
    """Send `count` more bytes of a body, one every `every`."""
    for _ in range(count):
        board.wait(every)
        connection.write(" ")


def assert_whole_refusal(connection, status, error):
    """`status` and `{"error": error}` arrived in full, on a connection the device closes."""
    head, _, body = connection.received.partition(b"\r\n\r\n")
    assert head.startswith(f"HTTP/1.1 {status}\r\n".encode()), connection.text
    assert b"\r\nConnection: close" in head
    assert body == f'{{"error":"{error}"}}'.encode()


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


def setup_lamp(board, *, screen_off_after=0, size=(1, 1), state=None):
    _, outputs, touch = panel_parts(board)
    network = start(board)
    headers = login(board, network)
    document = dashboard("Living room")
    document["settings"] = {"screen_off_after": screen_off_after, "wake_on_touch": True}
    document["pages"][0]["tiles"] = [{"id": "lamp", "type": "light", "pos": [0, 0],
        "size": list(size), "label": "Lamp", "binding": {"provider": "direct", "resource": "lamp"}}]
    publish(board, network, headers, document)
    assert post_state(board, network, headers, state or lamp_state()).status == 202
    ws = editor(board, network, headers)
    attached = board.console.line("provider direct gained an action consumer")
    send(ws, {"type": "provider_attach", "provider": "direct"})
    board.wait_until(attached, within=seconds(3))
    status = answer(board, network.http_client.get(BASE + "/status", headers=headers)).json()
    assert next(p for p in status["providers"] if p["id"] == "direct")["status"] == "online"
    board.wait(seconds(0.3))
    return network, headers, ws, outputs, touch


# slate_ui.c: UI_BAR_HEIGHT (56) rows of bar, then UI_MARGIN (14) of
# background above the tile at (0, 0), which spans rows 70-193 and columns
# 14-197. The 2-pixel outline of a pending or failed action is drawn outside
# the tile, so the rectangle compared here, inside the tile, never holds it.
BAR_EDGE_ROW = 56
# UI_GAP (12) rows of background below the tile, before grid row 1.
GAP_ROW = 200
TILE_ROWS = range(72, 180)
TILE_COLUMNS = range(16, 190)
# How far realign() looks for the bar's edge, either way: four rows.
REALIGN_LIMIT = 6400


def realign(rgb565, width):
    """The frame's bytes in panel order, undoing esp32sim's rotation (#215).

    esp32sim can hand over every frame after an RGB DMA restart rotated along
    its byte stream, by an amount that need not be a whole pixel. The bar's
    last row is one colour and the two rows below it are one other colour, the
    background, so there is exactly one offset within REALIGN_LIMIT bytes at
    which that edge lines up with BAR_EDGE_ROW, whole pixels included. The
    same background must also fill the two rows from GAP_ROW, under the tile.
    That rules out the edge between the frame's last row and the top of the
    bar, which a rotation of 52 to 60 rows would otherwise put there.
    """
    row = width * 2
    edge, gap = BAR_EDGE_ROW * row, GAP_ROW * row
    found = []
    for shift in range(-REALIGN_LIMIT, REALIGN_LIMIT + 1):
        bar = rgb565[edge - row + shift:edge + shift]
        below = rgb565[edge + shift:edge + 2 * row + shift]
        background = below[:2] * 2 * width
        if (bar[:2] != below[:2] and bar == bar[:2] * width and below == background
                and rgb565[gap + shift:gap + 2 * row + shift] == background):
            found.append(shift)
    if len(found) != 1:
        raise AssertionError(
            f"found {len(found)} offsets within {REALIGN_LIMIT} bytes at which the bar ends at "
            f"row {BAR_EDGE_ROW}, not one: esp32sim rotated the frame further, or the dashboard "
            "has changed (#215)"
        )
    shift = found[0]
    return rgb565[shift:] + rgb565[:shift]


def tile_pixels(board):
    """The RGB565 bytes inside the light tile at (0, 0), clock and bar excluded."""
    image = board.display.image()
    assert (image.width, image.height) == (800, 480)
    frame = realign(image.rgb565, image.width)
    return b"".join(frame[(y * image.width + TILE_COLUMNS.start) * 2:(y * image.width + TILE_COLUMNS.stop) * 2]
                    for y in TILE_ROWS)
