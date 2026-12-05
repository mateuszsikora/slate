"""Home Assistant credential validation over its WebSocket protocol."""

import json

from esp32tl.units import seconds

from slate_support import BASE, answer, login, start


def test_home_assistant_rejected_credentials_are_not_persisted(board):
    network = start(board)
    headers = login(board, network)
    endpoint = network.http.websocket("/api/websocket")
    connected = endpoint.next_connection()
    request = network.http_client.post(
        BASE + "/ha", json={"url": "http://ha.test", "token": "invalid-test-token"}, headers=headers
    )
    peer = board.wait_until(connected, within=seconds(10))
    auth = peer.next_message()
    peer.send_text('{"type":"auth_required","ha_version":"2026.12.0"}')
    message = json.loads(board.wait_until(auth, within=seconds(5)).text)
    assert message == {"type": "auth", "access_token": "invalid-test-token"}
    peer.send_text('{"type":"auth_invalid","message":"Invalid token"}')
    rejected = answer(board, request)
    assert rejected.status == 422 and rejected.json()["error"] == "ha_auth_invalid"
    stored = board.flash().nvs()["slate"]
    assert "ha_url" not in stored and "ha_token" not in stored


def test_home_assistant_disconnect_erases_credentials_and_answers_after_reload(board):
    network = start(board)
    headers = login(board, network)
    endpoint = network.http.websocket("/api/websocket")
    connected = endpoint.next_connection()
    request = network.http_client.post(
        BASE + "/ha", json={"url": "http://ha.test", "token": "valid-test-token"}, headers=headers
    )
    peer = board.wait_until(connected, within=seconds(10))
    auth = peer.next_message()
    peer.send_text('{"type":"auth_required","ha_version":"2026.12.0"}')
    board.wait_until(auth, within=seconds(5))
    peer.send_text('{"type":"auth_ok","ha_version":"2026.12.0"}')
    assert answer(board, request).status == 204
    stored = board.flash().nvs()["slate"]
    assert "ha_url" in stored

    # DELETE /ha runs on the configuration worker: it answers once the store is
    # erased and the provider has reloaded, never before.
    deleted = answer(board, network.http_client.request("DELETE", BASE + "/ha", headers=headers))
    assert deleted.status == 204, deleted.text
    stored = board.flash().nvs()["slate"]
    assert "ha_url" not in stored and "ha_token" not in stored
    configuration = answer(board, network.http_client.get(BASE + "/ha", headers=headers)).json()
    assert configuration == {"configured": False, "url": None}
