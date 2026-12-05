"""Configuration transitions preserve the last committed user dashboard."""

import pytest
from esp32tl.units import seconds

from slate_support import BASE, answer, dashboard, editor, login, panel_parts, publish, put_config, ready, send, start


@pytest.mark.parametrize("invalid", ["schema", "overlap", "duplicate_id"])
def test_invalid_publication_preserves_dashboard_across_reset(board, invalid):
    panel_parts(board)
    network = start(board)
    headers = login(board, network)
    saved = dashboard("Keep me")
    publish(board, network, headers, saved)
    candidate = dashboard("Reject me")
    if invalid == "schema":
        candidate["schema"] = 999
    else:
        tile = {"id": "first", "type": "sensor", "pos": [0, 0], "size": [1, 1],
                "binding": {"provider": "direct", "resource": "temperature"}}
        other = {**tile, "id": "second"} if invalid == "overlap" else {**tile, "pos": [1, 0]}
        candidate["pages"][0]["tiles"] = [tile, other]
    response = put_config(board, network, headers, candidate)
    assert response.status == 400, response.text
    assert answer(board, network.http_client.get(BASE + "/config", headers=headers)).json() == saved
    lease = network.dhcp.next_lease()
    board.reset()
    board.wait_until(lease, within=seconds(30))
    ready(board, network)
    headers = login(board, network)
    assert answer(board, network.http_client.get(BASE + "/config", headers=headers)).json() == saved


def test_preview_requires_edit_mode(board):
    panel_parts(board)
    network = start(board)
    headers = login(board, network)
    saved = dashboard("Saved")
    publish(board, network, headers, saved)
    refused = put_config(board, network, headers, dashboard("Preview"), transient=True)
    assert refused.status == 409 and refused.json()["error"] == "edit_mode_required"
    assert answer(board, network.http_client.get(BASE + "/config", headers=headers)).json() == saved


@pytest.mark.parametrize("leave", ["normal", "timeout"])
def test_leaving_edit_mode_restores_saved_dashboard(board, leave):
    panel_parts(board)
    network = start(board)
    headers = login(board, network)
    saved, preview = dashboard("Saved"), dashboard("Temporary")
    publish(board, network, headers, saved)
    ws = editor(board, network, headers)
    entered = board.console.line("mode changed to edit")
    send(ws, {"type": "mode", "mode": "edit"})
    board.wait_until(entered, within=seconds(2))
    publish(board, network, headers, preview, transient=True)
    assert answer(board, network.http_client.get(BASE + "/config", headers=headers)).json() == preview
    reverted = board.console.line("discarded transient dashboard on leaving edit mode")
    if leave == "normal":
        send(ws, {"type": "mode", "mode": "normal"})
    board.wait_until(reverted, within=seconds(65 if leave == "timeout" else 3))
    assert answer(board, network.http_client.get(BASE + "/config", headers=headers)).json() == saved


def test_preview_is_lost_on_reset_but_published_dashboard_survives(board):
    panel_parts(board)
    network = start(board)
    headers = login(board, network)
    saved, preview = dashboard("Saved A"), dashboard("Preview B")
    publish(board, network, headers, saved)
    ws = editor(board, network, headers)
    entered_edit = board.console.line("mode changed to edit")
    ws.send_text('{"type":"mode","mode":"edit"}')
    # Slate logs this transition; its protocol does not emit a mode ACK frame.
    board.wait_until(entered_edit, within=seconds(5))
    publish(board, network, headers, preview, transient=True)
    assert answer(board, network.http_client.get(BASE + "/config", headers=headers)).json() == preview

    lease = network.dhcp.next_lease()
    board.reset()
    board.wait_until(lease, within=seconds(30))
    ready(board, network)
    headers = login(board, network)
    assert answer(board, network.http_client.get(BASE + "/config", headers=headers)).json() == saved
    publish(board, network, headers, preview)
    lease = network.dhcp.next_lease()
    board.power_off()
    board.power_on()
    board.wait_until(lease, within=seconds(30))
    ready(board, network)
    headers = login(board, network)
    assert answer(board, network.http_client.get(BASE + "/config", headers=headers)).json() == preview
