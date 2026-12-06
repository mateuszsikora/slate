"""Network failures and unauthenticated WebSockets at actual transport boundaries."""

import json

import pytest
from esp32tl.units import seconds

from slate_support import BASE, answer, editor, login, next_type, ready, setup_lamp, start


def test_authenticated_websocket_survives_backlog_and_status_heartbeats(board):
    network, headers, ws, _, _ = setup_lamp(board)
    # The first status is behind boot-log replay. Previously this overflowed
    # slate_ws's 6 KiB stack around 10 s, before the next heartbeat.
    for _ in range(3):
        status = json.loads(board.wait_until(next_type(ws, "status"), within=seconds(20)).text)
        assert status["providers"]["direct"] == "online"
        assert status["heap_free"] > 0
        assert isinstance(status["lvgl_heap_free"], int)
    assert len(board.boots) == 1
    assert answer(board, network.http_client.get(BASE + "/status", headers=headers)).status == 200


@pytest.mark.parametrize("first_frame", [None, {"type": "auth", "token": "invalid"}, {"type": "mode", "mode": "edit"}])
def test_websocket_requires_authentication_before_any_other_message(board, first_frame):
    network = start(board)
    ws = network.websocket(BASE + "/ws")
    board.wait_until(ws.opened, within=seconds(3))
    if first_frame is not None:
        rejected = next_type(ws, "auth_invalid")
        ws.send_text(json.dumps(first_frame))
        board.wait_until(rejected, within=seconds(2))
    # Silence expires with a policy close; only rejected frames get auth_invalid.
    assert board.wait_until(ws.closed, within=seconds(7)).code == 1008
    assert [json.loads(m.text)["type"] for m in ws.messages] == (
        ["auth_invalid"] if first_frame is not None else [])


def test_wifi_reconnect_preserves_settings_and_serves_new_connections(board):
    network = start(board)
    headers = login(board, network)
    before = answer(board, network.http_client.get(BASE + "/status", headers=headers)).json()
    board.wifi.access_point_off()
    # Keep it unavailable across more than one reconnect attempt.
    board.wait(seconds(15))
    lease = network.dhcp.next_lease()
    board.wifi.access_point_on()
    board.wait_until(lease, within=seconds(60))
    ready(board, network)
    headers = login(board, network)
    after = answer(board, network.http_client.get(BASE + "/status", headers=headers)).json()
    assert after["network"]["sta_ssid"] == before["network"]["sta_ssid"]
    assert after["reboot_count"] == before["reboot_count"]
    assert after["uptime_s"] > before["uptime_s"]


def test_websocket_authentication_and_ping(board):
    network = start(board)
    ws = editor(board, network, login(board, network))
    # tools/direct/agent.py keeps its session alive with empty pings.
    empty = ws.next_pong(b"")
    ws.ping(b"")
    assert board.wait_until(empty, within=seconds(5)).data == b""
    pong = ws.next_pong(b"slate-ping")
    ws.ping(b"slate-ping")
    assert board.wait_until(pong, within=seconds(5)).data == b"slate-ping"
    ws.close()
    board.wait_until(ws.closed, within=seconds(5))
