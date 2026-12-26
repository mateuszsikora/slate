"""The setup interface exposes provisioning, not an administrative session."""

from esp32tl.interfaces.wifi import emulated_macs
from esp32tl.units import seconds

from slate_support import BASE, PIN, answer, ready


def test_setup_ap_exposes_info_but_not_status_or_sessions(board):
    # slate_store.c derives the SSID from the last three bytes of the base MAC.
    suffix = emulated_macs(board.profile.chip).station.replace(":", "")[-6:]
    network = board.wifi.station("slate-" + suffix)
    board.power_on()
    board.wait_until(network.is_leased, within=seconds(30))
    ready(board, network)
    info = answer(board, network.http_client.get(BASE + "/info"))
    assert info.status == 200
    assert isinstance(info.json(), dict)
    status = answer(board, network.http_client.get(BASE + "/status"))
    assert status.status == 401
    session = answer(board, network.http_client.post(BASE + "/session", json={"pin": PIN}))
    assert session.status == 401
    assert session.json() == {"error": "unauthorized"}


def test_setup_card_follows_each_failed_submission(board):
    suffix = emulated_macs(board.profile.chip).station.replace(":", "")[-6:]
    network = board.wifi.station("slate-" + suffix)
    board.power_on()
    board.wait_until(network.is_leased, within=seconds(30))
    ready(board, network)
    # The second failure has the same setup reason as the first; the card must
    # still be redrawn for the network that was submitted last.
    for ssid in ("absent-network-one", "absent-network-two"):
        shown = board.console.line('was configured for "' + ssid + '"')
        submitted = answer(board, network.http_client.post(
            BASE + "/wifi", json={"ssid": ssid, "password": "not-a-real-password"}))
        assert submitted.status == 202, submitted.text
        board.wait_until(shown, within=seconds(120))
