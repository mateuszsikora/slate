"""The setup interface exposes provisioning, not an administrative session."""

from esp32tl.interfaces.wifi import emulated_macs
from esp32tl.units import seconds

from slate_support import BASE, PIN, answer, assert_whole_refusal, open_request, ready, trickle


def join_setup_ap(board):
    # slate_store.c derives the SSID from the last three bytes of the base MAC.
    suffix = emulated_macs(board.profile.chip).station.replace(":", "")[-6:]
    network = board.wifi.station("slate-" + suffix)
    board.power_on()
    board.wait_until(network.is_leased, within=seconds(30))
    ready(board, network)
    return network


def test_setup_ap_exposes_info_but_not_status_or_sessions(board):
    network = join_setup_ap(board)
    info = answer(board, network.http_client.get(BASE + "/info"))
    assert info.status == 200
    assert isinstance(info.json(), dict)
    status = answer(board, network.http_client.get(BASE + "/status"))
    assert status.status == 401
    session = answer(board, network.http_client.post(BASE + "/session", json={"pin": PIN}))
    assert session.status == 401
    assert session.json() == {"error": "unauthorized"}


def test_setup_card_follows_each_failed_submission(board):
    network = join_setup_ap(board)
    # The second failure has the same setup reason as the first; the card must
    # still be redrawn for the network that was submitted last.
    for ssid in ("absent-network-one", "absent-network-two"):
        shown = board.console.line('was configured for "' + ssid + '"')
        submitted = answer(board, network.http_client.post(
            BASE + "/wifi", json={"ssid": ssid, "password": "not-a-real-password"}))
        assert submitted.status == 202, submitted.text
        board.wait_until(shown, within=seconds(120))


def test_trickled_wifi_form_holds_the_api_for_six_seconds_at_most(board):
    # Anyone in radio range can send this: POST /wifi needs no session on the setup AP.
    network = join_setup_ap(board)
    trickled = open_request(board, network, "POST", "/wifi", 511, sent="{")
    waiting = network.http_client.get(BASE + "/info")
    # A byte every 0.8 s never reaches the server's 5 s for one read; the whole body would take
    # almost seven minutes.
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
