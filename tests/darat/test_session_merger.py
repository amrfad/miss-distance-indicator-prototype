"""
[UT-IO-13..19] Unit tests for darat session_merger chronological merge & overlap deduplication.
"""

import json

import pytest

from darat.core.session_merger import merge_session_jsons
from tests.helpers.chunk_factories import build_event_dict, write_chunk_file

pytestmark = pytest.mark.unit


def test_when_multiple_chunks_merged_then_combines_sorts_and_renumbers_chronologically(tmp_path):
    """UT-IO-13: Multi-chunk merge preserves metadata, sorts chronologically, and renumbers 1..N."""
    c1_events = [
        build_event_dict(event_number=1, session_id="session_flight_01", start_sec=5.0, end_sec=5.4),
        build_event_dict(event_number=2, session_id="session_flight_01", start_sec=1.2, end_sec=1.6),
    ]
    c2_events = [
        build_event_dict(event_number=1, session_id="session_flight_01", start_sec=6.1, end_sec=6.5),
        build_event_dict(event_number=2, session_id="session_flight_01", start_sec=8.0, end_sec=8.4),
    ]
    p1 = write_chunk_file(str(tmp_path), "chunk_1.json", c1_events, chunk_offset=0.0)
    p2 = write_chunk_file(str(tmp_path), "chunk_2.json", c2_events, chunk_offset=5.0)

    merged_path = merge_session_jsons([p1, p2], str(tmp_path / "out"))
    merged = json.loads(open(merged_path, "r", encoding="utf-8").read())

    assert merged["session_id"] == "session_flight_01"
    assert merged["event_count"] == 4
    assert merged["chunk_count"] == 2
    assert [ev["event_number"] for ev in merged["events"]] == [1, 2, 3, 4]
    assert [ev["event_abs_start_sec"] for ev in merged["events"]] == [1.2, 5.0, 6.1, 8.0]


def test_when_overlapping_events_exist_within_tolerance_then_duplicate_removed(tmp_path):
    """UT-IO-14: Overlapping boundary events within tolerance_sec deduplicate to earliest detection."""
    e1 = build_event_dict(event_number=1, session_id="session_dup", start_sec=4.50, end_sec=4.90)
    e1_dup = build_event_dict(event_number=1, session_id="session_dup", start_sec=4.52, end_sec=4.92)
    e2 = build_event_dict(event_number=2, session_id="session_dup", start_sec=7.00, end_sec=7.40)
    p1 = write_chunk_file(str(tmp_path), "c1.json", [e1])
    p2 = write_chunk_file(str(tmp_path), "c2.json", [e1_dup, e2])

    merged_path = merge_session_jsons([p1, p2], str(tmp_path / "out"), tolerance_sec=0.05)
    merged = json.loads(open(merged_path, "r", encoding="utf-8").read())

    assert merged["event_count"] == 2
    assert [ev["event_number"] for ev in merged["events"]] == [1, 2]
    assert [ev["event_abs_start_sec"] for ev in merged["events"]] == pytest.approx([4.50, 7.00])


def test_when_single_chunk_merged_then_produces_valid_session_file(tmp_path):
    """UT-IO-15: Single-chunk session merges cleanly with chunk_count=1."""
    p = write_chunk_file(str(tmp_path), "single.json", [build_event_dict(start_sec=2.0, end_sec=2.5)])

    merged_path = merge_session_jsons([p], str(tmp_path / "out"))
    merged = json.loads(open(merged_path, "r", encoding="utf-8").read())

    assert merged["event_count"] == 1
    assert merged["chunk_count"] == 1


def test_when_chunks_contain_zero_events_then_merged_has_empty_events_list(tmp_path):
    """UT-IO-16: Empty chunks produce valid merged file with event_count=0."""
    p1 = write_chunk_file(str(tmp_path), "empty1.json", [])
    p2 = write_chunk_file(str(tmp_path), "empty2.json", [])

    merged_path = merge_session_jsons([p1, p2], str(tmp_path / "out"))
    merged = json.loads(open(merged_path, "r", encoding="utf-8").read())

    assert merged["event_count"] == 0
    assert merged["chunk_count"] == 2
    assert merged["events"] == []


@pytest.mark.parametrize("empty_input", [[], None])
def test_when_file_list_empty_or_none_then_returns_none(tmp_path, empty_input):
    """UT-IO-17: Empty or None chunk list returns None without writing files."""
    assert merge_session_jsons(empty_input, str(tmp_path)) is None


def test_when_missing_and_corrupt_files_mixed_with_valid_then_merges_valid_only(tmp_path):
    """UT-IO-18: Missing and malformed JSON chunks are skipped safely while valid chunks merge."""
    corrupt_file = tmp_path / "corrupt.json"
    corrupt_file.write_text("{broken_json: true", encoding="utf-8")
    missing_file = str(tmp_path / "does_not_exist.json")
    valid_file = write_chunk_file(
        str(tmp_path), "valid.json", [build_event_dict(event_number=1, start_sec=1.0, end_sec=1.5)]
    )

    merged_path = merge_session_jsons([missing_file, str(corrupt_file), valid_file], str(tmp_path / "out"))
    merged = json.loads(open(merged_path, "r", encoding="utf-8").read())

    assert merged["event_count"] == 1
    assert merged["chunk_count"] == 1
