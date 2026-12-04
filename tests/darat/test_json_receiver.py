"""
[UT-IO-19..24] Black-box tests for darat JsonReceiver framing, message forwarding, & deduplication.
Exercises public FileTransferManager -> JsonReceiver.receive_json() flow without private method calls.
"""

import json
import threading
from unittest.mock import MagicMock

import pytest

from darat.core.file_transfer import FileTransferManager
from darat.io.json_receiver import JsonReceiver

pytestmark = pytest.mark.unit


def _make_packet(payload: dict) -> bytes:
    return b"[START]\n" + json.dumps(payload).encode("utf-8") + b"\n[END]\n"


def _receive_packets(receiver: JsonReceiver, ft: FileTransferManager, chunk_batches: list[list[bytes]]) -> list[dict]:
    """Feed byte chunks through FileTransferManager while receive_json(continuous=False) runs."""
    saved_payloads: list[dict] = []

    def _on_saved(filepath: str) -> None:
        with open(filepath, "r", encoding="utf-8") as f:
            saved_payloads.append(json.load(f))

    for batch in chunk_batches:
        feeder_done = threading.Event()

        def _feed(chunks=batch, done=feeder_done):
            # Deliver chunks as soon as receive_json activates router
            for ch in chunks:
                ft.process_incoming_data(ch)
            done.set()

        orig_set_router = ft.set_json_router

        def _hooked_set_router(cb, _orig=orig_set_router, _feed_fn=_feed):
            _orig(cb)
            threading.Thread(target=_feed_fn, daemon=True).start()

        ft.set_json_router = _hooked_set_router  # type: ignore[method-assign]
        try:
            ok = receiver.receive_json(on_saved=_on_saved, continuous=False)
            assert ok is True
            feeder_done.wait(timeout=2.0)
        finally:
            ft.set_json_router = orig_set_router  # type: ignore[method-assign]

    return saved_payloads


@pytest.fixture
def receiver_harness(tmp_path):
    serial_mgr = MagicMock()
    serial_mgr.is_connected.return_value = True
    received_msgs: list[str] = []
    serial_mgr.on_message_received = received_msgs.append

    ft = FileTransferManager(log_callback=lambda _: None, save_directory=str(tmp_path))
    rx = JsonReceiver(serial_mgr, ft, log_callback=lambda _: None, save_directory=str(tmp_path))
    return rx, ft, received_msgs


def test_when_clean_and_split_marker_packets_arrive_then_saves_decoded_json(receiver_harness):
    """UT-IO-19: Single packet and split '[START]' marker across reads decode into identical JSON files."""
    rx, ft, _ = receiver_harness
    payload_a = {"test": 123, "events": []}
    payload_b = {"test": "split_marker", "events": []}
    split_packet = [b"[START]", b"\n" + json.dumps(payload_b).encode("utf-8") + b"\n[END]\n"]

    saved = _receive_packets(rx, ft, [[_make_packet(payload_a)], split_packet])

    assert [s["test"] for s in saved] == [123, "split_marker"]


def test_when_text_status_precedes_start_marker_then_forwards_message_and_saves_json(receiver_harness):
    """UT-IO-20: Text lines before [START] forward to serial_manager.on_message_received."""
    rx, ft, msgs = receiver_harness
    packet = b"OK:Recording stopped and processed\n" + _make_packet({"test": "msg_fwd", "events": []})

    saved = _receive_packets(rx, ft, [[packet]])

    assert len(saved) == 1 and saved[0]["test"] == "msg_fwd"
    assert "OK:Recording stopped and processed" in msgs


def test_when_overlapping_chunk_event_arrives_then_duplicate_is_dropped(receiver_harness):
    """UT-IO-21: Duplicate event overlapping [7.0, 7.4] vs [7.05, 7.45] in same session is dropped."""
    rx, ft, _ = receiver_harness
    chunk0 = {
        "session_id": "session_20260822_001",
        "events": [
            {
                "event_number": 1,
                "chunk_timestamp": "ts_chunk0",
                "event_abs_start_sec": 7.0,
                "event_abs_end_sec": 7.4,
                "tdoa": {"mic0-mic1": 0.0001},
            }
        ],
    }
    chunk1 = {
        "session_id": "session_20260822_001",
        "events": [
            {
                "event_number": 1,
                "chunk_timestamp": "ts_chunk1",
                "event_abs_start_sec": 7.05,
                "event_abs_end_sec": 7.45,
                "tdoa": {"mic0-mic1": 0.0001},
            },
            {
                "event_number": 2,
                "chunk_timestamp": "ts_chunk1",
                "event_abs_start_sec": 10.0,
                "event_abs_end_sec": 10.3,
                "tdoa": {"mic0-mic1": 0.0002},
            },
        ],
    }

    saved = _receive_packets(rx, ft, [[_make_packet(chunk0)], [_make_packet(chunk1)]])

    assert saved[0]["event_count"] == 1
    assert saved[1]["event_count"] == 1
    assert saved[1]["events"][0]["event_number"] == 2
    assert saved[1]["events"][0]["event_abs_start_sec"] == 10.0


def test_when_rapid_burst_events_do_not_overlap_then_both_preserved(receiver_harness):
    """UT-IO-22: Distinct rapid burst gunshots ([7.0, 7.2] and [7.35, 7.55]) are not falsely merged."""
    rx, ft, _ = receiver_harness
    payload = {
        "session_id": "session_burst",
        "events": [
            {"event_number": 1, "event_abs_start_sec": 7.0, "event_abs_end_sec": 7.2, "tdoa": {"mic0-mic1": 0.0001}},
            {"event_number": 2, "event_abs_start_sec": 7.35, "event_abs_end_sec": 7.55, "tdoa": {"mic0-mic1": 0.00015}},
        ],
    }

    saved = _receive_packets(rx, ft, [[_make_packet(payload)]])

    assert saved[0]["event_count"] == 2
    assert len(saved[0]["events"]) == 2


def test_when_legacy_chunks_without_abs_times_arrive_then_dedups_by_timestamp_and_event_num(receiver_harness):
    """UT-IO-23: Legacy payloads lacking abs timestamps fall back to (chunk_timestamp, event_number) dedup."""
    rx, ft, _ = receiver_harness
    p1 = {
        "events": [
            {"chunk_timestamp": "ts1", "event_number": 1, "tdoa": {}},
            {"chunk_timestamp": "ts1", "event_number": 2, "tdoa": {}},
        ]
    }
    p2 = {
        "events": [
            {"chunk_timestamp": "ts1", "event_number": 1, "tdoa": {}},
            {"chunk_timestamp": "ts2", "event_number": 3, "tdoa": {}},
        ]
    }

    saved = _receive_packets(rx, ft, [[_make_packet(p1)], [_make_packet(p2)]])

    assert saved[0]["event_count"] == 2
    assert saved[1]["event_count"] == 1
    assert saved[1]["events"][0]["event_number"] == 3


def test_when_reset_called_then_previously_seen_event_is_accepted_again(receiver_harness):
    """UT-IO-24: reset() clears deduplication memory for a new session."""
    rx, ft, _ = receiver_harness
    payload = {
        "session_id": "session_test",
        "events": [{"event_number": 1, "event_abs_start_sec": 5.0, "event_abs_end_sec": 5.3, "tdoa": {}}],
    }

    saved_before = _receive_packets(rx, ft, [[_make_packet(payload)]])
    rx.reset()
    saved_after = _receive_packets(rx, ft, [[_make_packet(payload)]])

    assert saved_before[0]["event_count"] == 1
    assert saved_after[0]["event_count"] == 1
