"""Never accept a recovered firmware panic as a successful scenario."""

import pytest


@pytest.fixture(autouse=True)
def no_firmware_panic(board):
    yield
    crashes = board.console.lines(
        r"Guru Meditation Error|A stack overflow in task|assert failed:|abort\(\) was called"
    )
    assert not crashes, "Firmware crashed:\n" + "\n".join(line.text for line in crashes)
