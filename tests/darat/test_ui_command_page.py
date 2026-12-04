"""
[IT-GUI-01..03] Offscreen GUI/bridge tests for darat SerialBridge command dispatch.
"""

from unittest.mock import MagicMock

import pytest

from darat.ui.services.serial_bridge import SerialBridge

pytestmark = pytest.mark.gui


def test_when_serial_bridge_disconnected_then_send_command_returns_false_and_logs_error(qapp, monkeypatch):
    """IT-GUI-01: Disconnected SerialBridge rejects command and emits error message signal."""
    bridge = SerialBridge()
    monkeypatch.setattr(bridge.manager, "is_connected", lambda: False)
    logs: list[str] = []
    bridge.message_received.connect(logs.append)

    result = bridge.send_command("START_REC")

    assert result is False
    assert any("[ERROR]" in log for log in logs)


def test_when_serial_bridge_connected_then_send_command_writes_newline_and_emits_signal(qapp, monkeypatch):
    """IT-GUI-02: Connected SerialBridge forwards newline-terminated command and emits command_sent."""
    bridge = SerialBridge()
    send_mock = MagicMock(return_value=True)
    monkeypatch.setattr(bridge.manager, "is_connected", lambda: True)
    monkeypatch.setattr(bridge.manager, "send_command", send_mock)
    sent: list[str] = []
    bridge.command_sent.connect(sent.append)

    result = bridge.send_command("STATUS")

    assert result is True
    send_mock.assert_called_once_with("STATUS\n")
    assert sent == ["STATUS"]


def test_when_serial_write_raises_exception_then_catches_and_emits_failure_log(qapp, monkeypatch):
    """IT-GUI-03: Serial transport exceptions are caught cleanly and reported via message_received."""
    bridge = SerialBridge()
    monkeypatch.setattr(bridge.manager, "is_connected", lambda: True)
    monkeypatch.setattr(
        bridge.manager,
        "send_command",
        MagicMock(side_effect=RuntimeError("Serial hardware disconnected")),
    )
    logs: list[str] = []
    bridge.message_received.connect(logs.append)

    result = bridge.send_command("START_REC")

    assert result is False
    assert any("Failed to send serial command" in log for log in logs)
