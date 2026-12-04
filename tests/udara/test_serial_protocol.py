"""
[UT-IO-01..05] Unit tests for udara SerialHandler framing, commands, & RESTART handling.
"""

from unittest.mock import MagicMock, patch

import pytest

from drone_system.io.serial_handler import END_MARKER, START_MARKER, SerialHandler
from drone_system.main import process_command

pytestmark = pytest.mark.unit


@patch("serial.Serial")
def test_when_connect_and_close_called_then_manages_serial_lifecycle(mock_serial_cls):
    """UT-IO-01: SerialHandler opens port cleanly and closes underlying serial handle."""
    mock_ser = MagicMock(is_open=True)
    mock_serial_cls.return_value = mock_ser
    handler = SerialHandler(port="/dev/test_port", baudrate=115200)

    assert handler.connect() is True
    assert handler.is_connected() is True
    handler.close()
    mock_ser.close.assert_called_once()


@patch("serial.Serial")
def test_when_read_command_called_then_strips_trailing_newline(mock_serial_cls):
    """UT-IO-02: Incoming serial command line is decoded and stripped."""
    mock_ser = MagicMock(is_open=True, readline=MagicMock(return_value=b"START_REC\n"))
    mock_serial_cls.return_value = mock_ser
    handler = SerialHandler(port="/dev/test_port", baudrate=115200)
    handler.connect()

    assert handler.read_command() == "START_REC"


@patch("serial.Serial")
def test_when_send_response_called_then_writes_newline_terminated_bytes(mock_serial_cls):
    """UT-IO-03: Serial response is newline-terminated and flushed immediately."""
    mock_ser = MagicMock(is_open=True)
    mock_serial_cls.return_value = mock_ser
    handler = SerialHandler(port="/dev/test_port", baudrate=115200)
    handler.connect()

    assert handler.send_response("OK:Ready") is True
    mock_ser.write.assert_called_with(b"OK:Ready\n")
    mock_ser.flush.assert_called()


@patch("serial.Serial")
def test_when_send_file_called_then_frames_payload_with_start_and_end_markers(mock_serial_cls, tmp_path):
    """UT-IO-04: File transmission wraps exact byte payload between START and END markers."""
    mock_ser = MagicMock(is_open=True)
    mock_serial_cls.return_value = mock_ser
    handler = SerialHandler(port="/dev/test_port", baudrate=115200)
    handler.connect()
    payload = b'{"status": "ok", "events": []}'
    file_path = tmp_path / "payload.json"
    file_path.write_bytes(payload)

    ok = handler.send_file(str(file_path))

    assert ok is True
    writes = [call[0][0] for call in mock_ser.write.call_args_list]
    assert writes[0] == START_MARKER
    assert payload in writes
    assert writes[-1] == END_MARKER
    mock_ser.flush.assert_called()


def test_when_restart_command_processed_then_sets_flag_and_raises_interrupt():
    """UT-IO-05: RESTART command acknowledges via serial, flags restart, and triggers shutdown."""
    audio_system = MagicMock(restart_requested=False)
    serial_handler = MagicMock()

    with pytest.raises(KeyboardInterrupt):
        process_command("RESTART", audio_system, serial_handler)

    assert audio_system.restart_requested is True
    serial_handler.send_response.assert_called_once_with("OK:Restarting drone system...")
