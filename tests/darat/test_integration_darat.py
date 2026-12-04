"""
[IT-COM-08..10] End-to-end software integration tests for the Ground (darat) data pipeline.
"""

import json
import threading
from unittest.mock import MagicMock

import numpy as np
import pytest

from darat.core.file_transfer import FileTransferManager
from darat.core.session_merger import merge_session_jsons
from darat.io.json_receiver import JsonReceiver
from darat.localization import ssl_registry
from darat.localization.process_json_tdoa import process_event_tdoa, save_results_to_file
from tests.helpers.chunk_factories import build_chunk_dict
from tests.helpers.tdoa_factories import PROTOTYPE_MIC_POSITIONS, build_ideal_tdoa

pytestmark = pytest.mark.integration


def test_when_two_chunk_packets_received_merged_and_localized_then_saves_accurate_3d_results(tmp_path):
    """IT-COM-08: End-to-end FileTransfer -> JsonReceiver -> merge_session_jsons -> SSL -> save_results."""
    ssl_registry.initialize()
    src_a = [3.0, 5.0, 4.0]
    src_b = [-2.0, 4.0, 3.0]

    chunk1 = build_chunk_dict(
        "c1.json",
        [
            {
                "event_number": 1,
                "session_id": "sess_e2e",
                "event_abs_start_sec": 1.0,
                "event_abs_end_sec": 1.4,
                "tdoa": build_ideal_tdoa(src_a, PROTOTYPE_MIC_POSITIONS),
            }
        ],
        session_id="sess_e2e",
    )
    chunk2 = build_chunk_dict(
        "c2.json",
        [
            {
                "event_number": 1,
                "session_id": "sess_e2e",
                "event_abs_start_sec": 1.02,  # overlap duplicate of event 1
                "event_abs_end_sec": 1.42,
                "tdoa": build_ideal_tdoa(src_a, PROTOTYPE_MIC_POSITIONS),
            },
            {
                "event_number": 2,
                "session_id": "sess_e2e",
                "event_abs_start_sec": 6.0,
                "event_abs_end_sec": 6.4,
                "tdoa": build_ideal_tdoa(src_b, PROTOTYPE_MIC_POSITIONS),
            },
        ],
        chunk_offset=1.0,
        session_id="sess_e2e",
    )

    serial_mgr = MagicMock(is_connected=MagicMock(return_value=True), on_message_received=None)
    ft = FileTransferManager(log_callback=lambda _: None, save_directory=str(tmp_path))
    rx = JsonReceiver(serial_mgr, ft, log_callback=lambda _: None, save_directory=str(tmp_path))

    saved_files: list[str] = []
    for idx, chunk in enumerate((chunk1, chunk2)):
        rx_dir = tmp_path / f"rx_{idx}"
        rx_dir.mkdir()
        rx.save_directory = str(rx_dir)
        pkt = b"[START]\n" + json.dumps(chunk).encode("utf-8") + b"\n[END]\n"
        orig_set = ft.set_json_router

        def _hook(cb, _orig=orig_set, _p=pkt):
            _orig(cb)
            threading.Thread(target=lambda: ft.process_incoming_data(_p), daemon=True).start()

        ft.set_json_router = _hook  # type: ignore[method-assign]
        try:
            assert rx.receive_json(on_saved=saved_files.append, continuous=False) is True
        finally:
            ft.set_json_router = orig_set  # type: ignore[method-assign]

    merged_path = merge_session_jsons(saved_files, str(tmp_path / "merged"), tolerance_sec=0.05)
    merged = json.loads(open(merged_path, "r", encoding="utf-8").read())
    assert merged["event_count"] == 2

    results = []
    for ev in merged["events"]:
        pos, size, info = process_event_tdoa(ev, PROTOTYPE_MIC_POSITIONS, method="rotating_multilat")
        results.append(
            {
                "event_number": ev["event_number"],
                "estimated_position": pos,
                "cluster_size": size,
                "clusters_info": info,
            }
        )

    assert np.linalg.norm(np.array(results[0]["estimated_position"]) - np.array(src_a)) < 1e-3
    assert np.linalg.norm(np.array(results[1]["estimated_position"]) - np.array(src_b)) < 1e-3

    out_txt = tmp_path / "e2e_results.txt"
    save_results_to_file(merged, results, PROTOTYPE_MIC_POSITIONS, str(out_txt))
    txt = out_txt.read_text(encoding="utf-8")
    assert "e1 = [3.00, 5.00, 4.00]" in txt
    assert "e2 = [-2.00, 4.00, 3.00]" in txt
