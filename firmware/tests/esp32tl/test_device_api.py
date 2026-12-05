"""HTTP authentication, configuration validation and persistent device settings."""

import pytest
from esp32tl.net.client import ConnectionEnded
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
    exchange = network.http_client.post(
        BASE + "/session", json={"pin": PIN} if send_pin_while_blocked else None
    )
    try:
        blocked = answer(board, exchange)
    except ConnectionEnded:
        # Preserve this separately from a generic timeout or an unrelated reset.
        # Ownership is unresolved: Slate closes an unread request body; the
        # captured stream contains only the beginning of its 429 response.
        if (send_pin_while_blocked and exchange.connection.state == "reset"
                and exchange.connection.received == (
                    b"HTTP/1.1 429 Too Many Requests\r\n"
                    b"Content-Type: application/json\r\nContent-Length: 21\r\n"
                )):
            pytest.xfail("429 response truncated before TCP reset on unread PIN body; ownership unresolved")
        raise
    assert blocked.status == 429
    board.wait(seconds(30))
    login(board, network, pin=PIN)
