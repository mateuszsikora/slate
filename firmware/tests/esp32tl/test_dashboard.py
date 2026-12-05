"""Panel initialization and dashboard activation, including missing devices."""

from esp32tl.units import seconds

from slate_support import BASE, answer, dashboard, login, panel_parts, publish, put_config, start


def test_panel_boot_and_dashboard_publication(board, tmp_path):
    mode, outputs, touch = panel_parts(board)
    network = start(board)
    headers = login(board, network)
    publish(board, network, headers, dashboard("Production dashboard"))
    board.wait(seconds(1))
    assert mode.writes and outputs.writes and touch.reads
    assert outputs.contents(0)[0] & 4, "CH422G EXIO2 backlight is off"
    picture = board.display.image()
    assert (picture.width, picture.height) == (800, 480)
    assert len(set(picture.rgb565)) > 2, "frame is unexpectedly blank"
    picture.save_png(tmp_path / "dashboard.png")
    stored = answer(board, network.http_client.get(BASE + "/config", headers=headers))
    assert stored.status == 200 and stored.json() == dashboard("Production dashboard")


def test_dashboard_without_panel_models_is_not_activated(board):
    network = start(board)
    headers = login(board, network)
    document = dashboard("Home")
    validated = answer(board, network.http_client.post(
        BASE + "/config/validate", json=document, headers=headers
    ))
    assert validated.status == 204, validated.text
    response = put_config(board, network, headers, document)
    assert response.status == 500 and response.json() == {"error": "apply_failed"}
    board.console.expect_exact("display degraded: ESP_ERR_INVALID_STATE", timeout=1)
