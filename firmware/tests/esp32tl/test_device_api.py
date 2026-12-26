"""HTTP authentication, configuration validation and persistent device settings."""

import json

import pytest
from esp32tl.units import seconds

from slate_support import (
    BASE, PIN, SSID, answer, assert_whole_refusal, dashboard, login, open_request, panel_parts, ready,
    start, trickle,
)


def test_status_requires_a_session(board):
    network = start(board)
    denied = answer(board, network.http_client.get(BASE + "/status"))
    assert denied.status == 401
    assert denied.json()["error"] == "unauthorized"
    headers = login(board, network)
    status = answer(board, network.http_client.get(BASE + "/status", headers=headers))
    assert status.status == 200
    assert status.json()["network"]["sta_ssid"] == SSID


def test_invalid_dashboard_is_rejected_without_changing_configuration(board):
    network = start(board)
    headers = login(board, network)
    before = answer(board, network.http_client.get(BASE + "/config", headers=headers))
    invalid = answer(board, network.http_client.post(
        BASE + "/config/validate", json={}, headers=headers
    ))
    assert invalid.status == 400
    after = answer(board, network.http_client.get(BASE + "/config", headers=headers))
    assert (after.status, after.body) == (before.status, before.body)


@pytest.mark.parametrize("kind", ["reset", "power_cycle"])
def test_restart_preserves_wifi_credentials_and_increments_boot_count(board, kind):
    network = start(board)
    headers = login(board, network)
    before = answer(board, network.http_client.get(BASE + "/status", headers=headers)).json()
    lease = network.dhcp.next_lease()
    if kind == "reset":
        board.reset()
    else:
        board.power_off()
        board.wait(seconds(2))
        board.power_on()
    board.wait_until(lease, within=seconds(30))
    ready(board, network)
    headers = login(board, network)
    response = answer(board, network.http_client.get(BASE + "/status", headers=headers))
    assert response.status == 200
    after = response.json()
    assert after["network"]["sta_ssid"] == SSID
    assert after["reboot_count"] == before["reboot_count"] + 1
    assert board.flash().nvs()["slate"]["wifi_ssid"] == SSID


@pytest.mark.parametrize("send_pin_while_blocked", [False, True])
def test_pin_lockout_expires_on_the_device_clock(board, send_pin_while_blocked):
    network = start(board, pin=PIN)
    for _ in range(4):
        rejected = answer(board, network.http_client.post(BASE + "/session", json={"pin": "9999"}))
        assert rejected.status == 401
    fifth = answer(board, network.http_client.post(BASE + "/session", json={"pin": "9999"}))
    assert fifth.status == 429
    assert fifth.headers["retry-after"] == "30"
    blocked = answer(board, network.http_client.post(
        BASE + "/session", json={"pin": PIN} if send_pin_while_blocked else None
    ))
    assert blocked.status == 429
    assert 0 < int(blocked.headers["retry-after"]) <= 30
    assert blocked.json() == {"error": "try_later"}
    board.wait(seconds(30))
    login(board, network, pin=PIN)


def announce_upload(board, network, length, sent):
    """Declare a body of `length` bytes on a request the panel refuses, and send only `sent`."""
    return open_request(board, network, "PUT", "/config", length, sent=sent)


@pytest.mark.parametrize("length", [300, 1024])
def test_refusal_reaches_a_client_that_sent_a_small_body(board, length):
    # slate_api.c: REFUSED_BODY_MAX (1024) is the largest body read before the close.
    network = start(board)
    refused = answer(board, network.http_client.request("PUT", BASE + "/config", "x" * length))
    assert refused.status == 401
    assert refused.json() == {"error": "unauthorized"}


def test_large_stalled_body_does_not_hold_the_api(board):
    network = start(board)
    stalled = announce_upload(board, network, 1_000_000, sent="x")
    info = board.wait_until(network.http_client.get(BASE + "/info").response, within=seconds(0.5))
    assert info.status == 200
    # Only the status: over 1024 bytes a refusal may be cut short. This one ends in a FIN
    # because the parser took the single body byte in the same read as the headers.
    board.wait_until(stalled.closed, within=seconds(0.5))
    assert stalled.received.startswith(b"HTTP/1.1 401 Unauthorized\r\n"), stalled.text


def test_trickled_small_body_holds_the_api_for_a_second_at_most(board):
    network = start(board)
    trickled = announce_upload(board, network, 1024, sent="x")
    waiting = network.http_client.get(BASE + "/info")
    # A byte every 0.2 s never reaches a per-read timeout; the whole body would take 200 s.
    for _ in range(4):
        board.wait(seconds(0.2))
        trickled.write("x")
    assert waiting.connection.received == b""
    # slate_api.c: REFUSED_BODY_BUDGET_US is 1 s, of which 0.8 s has passed.
    info = board.wait_until(waiting.response, within=seconds(0.5))
    assert info.status == 200
    board.wait_until(trickled.closed, within=seconds(0.5))
    assert_whole_refusal(trickled, "401 Unauthorized", "unauthorized")


def test_body_that_never_starts_holds_the_api_until_the_server_times_out(board):
    # esp_http_server calls no handler before the first byte of a declared body,
    # so the bound here is its own recv_wait_timeout (5 s), not Slate's policy.
    network = start(board)
    silent = announce_upload(board, network, 1_000_000, sent="")
    info = board.wait_until(network.http_client.get(BASE + "/info").response, within=seconds(6))
    assert info.status == 200
    board.wait_until(silent.closed, within=seconds(0.5))
    assert silent.received.startswith(b"HTTP/1.1 408 Request Timeout\r\n")


def test_trickled_pin_body_holds_the_api_for_six_seconds_at_most(board):
    network = start(board, pin=PIN)
    trickled = open_request(board, network, "POST", "/session", 63, sent="{")
    waiting = network.http_client.get(BASE + "/info")
    # A byte every 0.8 s never reaches the server's 5 s for one read; the whole body would take 50 s.
    trickle(board, trickled, every=seconds(0.8), count=6)
    # slate_api.c: SMALL_BODY_BUDGET_US gives the whole body 5 s, of which 4.8 s has passed.
    assert waiting.connection.received == b""
    # This byte arrives during the 1 s the refusal spends discarding the rest of the body
    # (REFUSED_BODY_BUDGET_US), which ends 6 s after the first.
    trickle(board, trickled, every=seconds(0.8), count=1)
    info = board.wait_until(waiting.response, within=seconds(1))
    assert info.status == 200
    board.wait_until(trickled.closed, within=seconds(0.5))
    assert_whole_refusal(trickled, "400 Bad Request", "truncated")


def test_pin_body_sent_in_pieces_within_the_limit_opens_a_session(board):
    network = start(board, pin=PIN)
    body = json.dumps({"pin": PIN})
    connection = open_request(board, network, "POST", "/session", len(body), sent=body[:4])
    # 4 s in all, inside the 5 s a body of up to 1024 bytes gets.
    for piece in (body[4:9], body[9:]):
        board.wait(seconds(2))
        connection.write(piece)
    reply = board.wait_until(connection.next_data(until=b"}", start=0), within=seconds(2))
    head, _, payload = reply.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200 OK\r\n"), connection.text
    assert len(json.loads(payload)["token"]) == 32
    # The same connection serves the next request with the server's own 5 s before a body
    # starts, not the 3 s the limit above had left at its last read: the receive timeout was
    # restored.
    start_next = len(connection.received)
    connection.write(f"POST {BASE}/session HTTP/1.1\r\nHost: slate\r\nContent-Length: {len(body)}\r\n\r\n")
    board.wait(seconds(4))
    connection.write(body)
    reply = board.wait_until(connection.next_data(until=b"}", start=start_next), within=seconds(2))
    assert reply.startswith(b"HTTP/1.1 200 OK\r\n"), connection.text


def test_trickled_dashboard_holds_the_api_for_thirty_seconds_at_most(board):
    network = start(board)
    headers = login(board, network)
    trickled = open_request(board, network, "PUT", "/config", 2048, sent="{", headers=headers)
    waiting = network.http_client.get(BASE + "/info")
    # A byte every 4 s never reaches the server's 5 s for one read; the whole body would take
    # more than two hours.
    trickle(board, trickled, every=seconds(4), count=7)
    # slate_api.c: LARGE_BODY_BUDGET_US gives a body over 1024 bytes 30 s, of which 28 s has passed.
    assert waiting.connection.received == b""
    info = board.wait_until(waiting.response, within=seconds(3))
    assert info.status == 200
    # Nothing is discarded above 1024 bytes, but no byte arrives between the panel's last read
    # and its close, so the close is a FIN and the refusal arrives whole.
    board.wait_until(trickled.closed, within=seconds(0.5))
    assert_whole_refusal(trickled, "400 Bad Request", "invalid_json")


def test_dashboard_sent_in_pieces_within_the_limit_is_saved(board):
    panel_parts(board)
    network = start(board)
    headers = login(board, network)
    document = dashboard("Sent in pieces")
    body = json.dumps(document, indent=64)
    # slate_api.c: above REFUSED_BODY_MAX (1024 bytes) the body gets LARGE_BODY_BUDGET_US.
    assert len(body) > 1024
    pieces = [body[at:at + 400] for at in range(0, len(body), 400)]
    connection = open_request(board, network, "PUT", "/config", len(body), sent=pieces[0],
                              headers=headers)
    # 12 s in all, past the 5 s a small body gets, and no gap reaches the server's 5 s for one read.
    for piece in pieces[1:]:
        board.wait(seconds(4))
        connection.write(piece)
    reply = board.wait_until(connection.next_data(until=b"\r\n\r\n", start=0), within=seconds(5))
    assert reply.startswith(b"HTTP/1.1 204 No Content\r\n"), connection.text
    saved = answer(board, network.http_client.get(BASE + "/config", headers=headers))
    assert saved.json() == document
