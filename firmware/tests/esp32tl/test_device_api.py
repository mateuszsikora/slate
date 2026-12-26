"""HTTP authentication, configuration validation and persistent device settings."""

import pytest
from esp32tl.units import seconds

from slate_support import BASE, PIN, SSID, answer, login, ready, start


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
    connection = network.connect(80)
    board.wait_until(connection.established, within=seconds(2))
    connection.write(f"PUT {BASE}/config HTTP/1.1\r\nHost: slate\r\nContent-Length: {length}\r\n\r\n{sent}")
    return connection


def assert_whole_401(connection):
    head, _, body = connection.received.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 401 Unauthorized\r\n"), connection.text
    assert b"\r\nConnection: close" in head
    assert body == b'{"error":"unauthorized"}'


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
    assert_whole_401(trickled)


def test_body_that_never_starts_holds_the_api_until_the_server_times_out(board):
    # esp_http_server calls no handler before the first byte of a declared body,
    # so the bound here is its own recv_wait_timeout (5 s), not Slate's policy.
    network = start(board)
    silent = announce_upload(board, network, 1_000_000, sent="")
    info = board.wait_until(network.http_client.get(BASE + "/info").response, within=seconds(6))
    assert info.status == 200
    board.wait_until(silent.closed, within=seconds(0.5))
    assert silent.received.startswith(b"HTTP/1.1 408 Request Timeout\r\n")
