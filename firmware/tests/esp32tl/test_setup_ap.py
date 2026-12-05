"""The setup interface exposes provisioning, not an administrative session."""

from esp32tl.interfaces.wifi import emulated_macs
from esp32tl.units import seconds

from slate_support import BASE, answer, ready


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
    session = answer(board, network.http_client.post(BASE + "/session", json={}))
    assert session.status == 401
