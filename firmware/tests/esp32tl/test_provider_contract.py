"""Direct-provider boundaries, independent of upstream automation systems."""

import json

import pytest
from esp32tl.units import seconds

from slate_support import (BASE, answer, editor, lamp_state, login, messages_of_type, next_type,
                           post_state, ready, resources, send, setup_lamp, tap)


@pytest.mark.parametrize("fault,status,error", [
    ("unbound", 404, "resource_not_bound"),
    ("kind", 409, "kind_mismatch"),
    ("state", 400, "invalid_state"),
])
def test_refused_snapshot_keeps_last_confirmed_value(board, fault, status, error):
    network, headers, _, _, _ = setup_lamp(board)
    snapshot = lamp_state("on")
    if fault == "unbound":
        snapshot["resource"] = "not-on-dashboard"
    elif fault == "kind":
        snapshot.update(kind="sensor", state={"value": 22}, capabilities={})
    else:
        snapshot["state"] = {"power": "not-a-power-state"}
    refused = post_state(board, network, headers, snapshot)
    assert refused.status == status and refused.json()["error"] == error
    stored = resources(board, network, headers)
    assert len(stored) == 1 and stored[0]["state"]["power"] == "off"


def test_second_consumer_cannot_steal_actions(board):
    network, headers, owner, _, touch = setup_lamp(board)
    contender = editor(board, network, headers)
    rejected = next_type(contender, "error")
    send(contender, {"type": "provider_attach", "provider": "direct"})
    assert json.loads(board.wait_until(rejected, within=seconds(2)).text)["error"] == "provider_busy"
    action = next_type(owner, "action")
    tap(board, touch)
    assert json.loads(board.wait_until(action, within=seconds(2)).text)["resource"] == "lamp"
    assert not messages_of_type(contender, "action")


def test_external_key_has_limited_scope_and_revocation_closes_socket(board):
    network, admin, _, _, _ = setup_lamp(board)
    created = answer(board, network.http_client.post(BASE + "/integration-keys", json={"name": "Test agent"}, headers=admin))
    assert created.status == 201
    key = created.json()
    external = {"Authorization": "Bearer " + key["token"]}
    denied = answer(board, network.http_client.get(BASE + "/status", headers=external))
    assert denied.status == 401
    assert post_state(board, network, external, lamp_state("on")).status == 202
    metadata = answer(board, network.http_client.get(BASE + "/integration-keys", headers=admin))
    assert key["token"] not in metadata.text
    assert metadata.json()["keys"] == [{"id": key["id"], "name": "Test agent"}]
    ws = editor(board, network, external)
    board.wait(seconds(1))
    assert [json.loads(m.text)["type"] for m in ws.messages] == ["auth_ok"]
    revoked = answer(board, network.http_client.request("DELETE", BASE + "/integration-keys?id=" + key["id"], headers=admin))
    assert revoked.status == 204
    # Revocation deliberately terminates the HTTP server session at TCP level.
    board.wait_until(ws.connection.closed, within=seconds(3))
    assert answer(board, network.http_client.get(BASE + "/resources?provider=direct", headers=external)).status == 401


def test_station_drop_releases_consumer_for_a_new_session(board):
    network, _, owner, _, _ = setup_lamp(board)
    # A short outage need not kill the consumer's socket; the panel closes the
    # session itself so that slate_ws and slate_direct agree nothing is attached.
    released = board.console.line("provider direct lost its action consumer")
    board.wifi.access_point_off()
    board.wait_until(released, within=seconds(30))
    lease = network.dhcp.next_lease()
    board.wifi.access_point_on()
    board.wait_until(lease, within=seconds(60))
    ready(board, network)
    headers = login(board, network)
    replacement = editor(board, network, headers)
    attached = board.console.line("provider direct gained an action consumer")
    send(replacement, {"type": "provider_attach", "provider": "direct"})
    board.wait_until(attached, within=seconds(3))
    assert not messages_of_type(replacement, "error")
    status = answer(board, network.http_client.get(BASE + "/status", headers=headers)).json()
    assert next(p for p in status["providers"] if p["id"] == "direct")["status"] == "online"
