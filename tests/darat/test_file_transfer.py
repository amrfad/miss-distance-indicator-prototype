"""
[UT-IO-06..13] Unit tests for darat FileTransferManager & extension mapping.
"""

import pytest

from darat.core.file_transfer import FileTransferManager, get_file_type

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "ext,expected_label",
    [
        (".mp4", "Video"),
        (".wav", "Audio"),
        (".txt", "Text"),
        (".json", "JSON"),
        (".xyz", "Unknown"),
    ],
)
def test_when_extension_queried_then_maps_to_expected_file_type(ext, expected_label):
    """UT-IO-06: get_file_type maps supported extensions and defaults unknowns to 'Unknown'."""
    assert get_file_type(ext) == expected_label


def test_when_file_transfer_manager_initialized_then_state_is_idle(tmp_path):
    """UT-IO-07: Initial FileTransferManager state is idle with empty filename and zero size."""
    ft = FileTransferManager(log_callback=lambda _: None, save_directory=str(tmp_path))
    assert ft.receiving_file is False
    assert ft.current_file_name == ""
    assert ft.expected_file_size == 0


def test_when_valid_start_header_received_then_enters_receiving_state(tmp_path):
    """UT-IO-08: Valid START header parses filename and expected byte length."""
    ft = FileTransferManager(log_callback=lambda _: None, save_directory=str(tmp_path))

    ft.handle_file_start("START\n:recording.wav:1024")

    assert ft.receiving_file is True
    assert ft.current_file_name == "recording.wav"
    assert ft.expected_file_size == 1024


@pytest.mark.parametrize(
    "header,expected_log_substr",
    [
        ("INVALID_HEADER_WITHOUT_COLONS", "Invalid"),
        ("START\n:malicious_script.exe:2048", "Unsupported"),
    ],
)
def test_when_invalid_or_unsupported_start_header_received_then_remains_idle(
    tmp_path, header, expected_log_substr
):
    """UT-IO-09: Malformed headers and disallowed extensions are rejected without entering receiving state."""
    logs = []
    ft = FileTransferManager(log_callback=logs.append, save_directory=str(tmp_path))

    ft.handle_file_start(header)

    assert ft.receiving_file is False
    assert any(expected_log_substr in m for m in logs)


def test_when_file_end_called_without_active_transfer_then_logs_warning(tmp_path):
    """UT-IO-10: Calling handle_file_end while idle logs diagnostic without crashing."""
    logs = []
    ft = FileTransferManager(log_callback=logs.append, save_directory=str(tmp_path))

    ft.handle_file_end()

    assert any("not receiving file" in m for m in logs)


@pytest.mark.parametrize(
    "filename,payload",
    [
        ("recording.wav", b"RIFF....WAVEfmt test_audio_content"),
        ("output.txt", b"Hello, world!"),
    ],
)
def test_when_file_transfer_completes_then_writes_exact_bytes_and_resets_state(
    tmp_path, filename, payload
):
    """UT-IO-11: Completed transfer writes exact binary/text payload to disk and resets state to idle."""
    ft = FileTransferManager(log_callback=lambda _: None, save_directory=str(tmp_path))
    ft.handle_file_start(f"START\n:{filename}:{len(payload)}")
    ft.process_incoming_data(payload)

    ft.handle_file_end()

    saved = tmp_path / filename
    assert saved.exists() is True
    assert saved.read_bytes() == payload
    assert ft.receiving_file is False
    assert ft.current_file_name == ""
    assert ft.expected_file_size == 0
    assert len(ft.file_buffer) == 0


def test_when_json_router_set_and_cleared_then_controls_data_interception(tmp_path):
    """UT-IO-12: JSON router intercepts incoming bytes when active and restores text logging when cleared."""
    logs = []
    routed = []
    ft = FileTransferManager(log_callback=logs.append, save_directory=str(tmp_path))

    ft.set_json_router(routed.append)
    ft.process_incoming_data(b'{"status":"streaming"}')
    assert routed == [b'{"status":"streaming"}']

    ft.clear_json_router()
    ft.process_incoming_data(b"Hello from drone\n")
    assert len(routed) == 1
    assert any("Received:" in m for m in logs)
