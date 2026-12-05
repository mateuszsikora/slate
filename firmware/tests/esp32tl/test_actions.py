"""Touch -> production action bus -> external consumer -> confirmed state."""

import json

import pytest
from esp32tl.units import seconds

from slate_support import (lamp_state, messages_of_type, next_type, post_state, resources, send,
                           setup_lamp, tap, tile_pixels)


@pytest.mark.parametrize("outcome", ["confirmed", "rejected", "accepted_without_state", "no_reply"])
def test_light_action_feedback(board, outcome):
    network, headers, ws, _, touch = setup_lamp(board)
    off = tile_pixels(board)
    action = next_type(ws, "action")
    tap(board, touch)
    command = json.loads(board.wait_until(action, within=seconds(2)).text)
    assert (command["provider"], command["resource"], command["action"]) == ("direct", "lamp", "toggle")
    assert resources(board, network, headers)[0]["state"]["power"] == "off"
    assert tile_pixels(board) != off, "optimistic UI did not change"
    # A pending action must not dispatch another toggle from a second tap.
    tap(board, touch)
    if outcome != "no_reply":
        send(ws, {"type": "action_result", "id": command["id"], "success": outcome != "rejected"})
    if outcome == "confirmed":
        assert post_state(board, network, headers, lamp_state("on")).status == 202
    # slate_action.c: ACTION_TIMEOUT_US (3 s) + ERROR_VISIBLE_US (1.5 s)
    # plus 0.5 s for repaint.
    board.wait(seconds(5))
    actual = resources(board, network, headers)[0]["state"]["power"]
    assert actual == ("on" if outcome == "confirmed" else "off")
    assert (tile_pixels(board) != off) == (outcome == "confirmed")
    assert len(messages_of_type(ws, "action")) == 1


def test_first_touch_wakes_without_operating_the_light(board):
    network, headers, ws, outputs, touch = setup_lamp(board, screen_off_after=1)
    assert outputs.contents(0)[0] & 4, "backlight never turned on before idle"
    board.wait_until(lambda: not outputs.contents(0)[0] & 4, within=seconds(65))
    before = len(messages_of_type(ws, "action"))
    tap(board, touch)
    board.wait_until(lambda: bool(outputs.contents(0)[0] & 4), within=seconds(2))
    assert len(messages_of_type(ws, "action")) == before
    assert resources(board, network, headers)[0]["state"]["power"] == "off"
    action = next_type(ws, "action")
    tap(board, touch)
    assert json.loads(board.wait_until(action, within=seconds(2)).text)["action"] == "toggle"


def test_consumer_disconnect_reverts_pending_action(board):
    network, headers, ws, _, touch = setup_lamp(board)
    off = tile_pixels(board)
    action = next_type(ws, "action")
    tap(board, touch)
    board.wait_until(action, within=seconds(2))
    ws.reset()
    # slate_action.c: ERROR_VISIBLE_US (1.5 s) ends before ACTION_TIMEOUT_US
    # (3 s). Start this wait after the pending action is observed.
    board.wait(seconds(2))
    assert tile_pixels(board) == off
    assert resources(board, network, headers)[0]["state"]["power"] == "off"
