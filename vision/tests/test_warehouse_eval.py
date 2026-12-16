"""Unit tests for warehouse_eval bipartite matching and adjacent transition counters."""
from __future__ import annotations

from benchmarks.warehouse_eval import count_adjacent_transitions, evaluate_recording, match_frame_bipartite


def test_adjacent_transition_counting_aba_and_repetitions() -> None:
    assert count_adjacent_transitions([]) == 0
    assert count_adjacent_transitions(["forklift"]) == 0
    assert count_adjacent_transitions(["forklift", "forklift"]) == 0
    assert count_adjacent_transitions(["forklift", "pallet_truck", "forklift"]) == 2
    assert count_adjacent_transitions(["1", "1", "2", "2", "1"]) == 2


def test_bipartite_matching_prevents_double_credit_and_greedy_loss() -> None:
    # Two overlapping GT boxes and two predictions:
    # gt0 overlaps pred0 (high) and pred1 (medium); gt1 overlaps pred0 (medium) and pred1 (none).
    # Greedy matching by gt1 first would take pred0, leaving gt0 with pred1, wait—or if gt0 takes pred0,
    # both get matched. Test a case where one prediction overlaps both GTs (must not credit both)
    gt = [
        {"object_id": "a", "label": "pallet", "xyxy": [0.1, 0.1, 0.4, 0.4], "visibility": "visible"},
        {"object_id": "b", "label": "pallet", "xyxy": [0.2, 0.2, 0.5, 0.5], "visibility": "visible"},
    ]
    preds_single = [{"label": "pallet", "xyxy": [0.15, 0.15, 0.45, 0.45], "track_id": "1", "confidence": 0.9}]
    matches, unmatched = match_frame_bipartite(gt, preds_single, iou_threshold=0.2)
    assert len(matches) == 1
    assert unmatched == []

    # Case where greedy would lose a valid match:
    # gt0 has IoU 0.6 with pred0 and 0.4 with pred1; gt1 has IoU 0.5 with pred0 and 0.0 with pred1.
    # If gt0 greedily took pred0, gt1 would be unmatched (1 match). Bipartite assigns gt0->pred1, gt1->pred0 (2 matches)!
    gt2 = [
        {"object_id": "a", "label": "pallet", "xyxy": [0.0, 0.0, 0.5, 0.5], "visibility": "visible"},
        {"object_id": "b", "label": "pallet", "xyxy": [0.3, 0.0, 0.7, 0.5], "visibility": "visible"},
    ]
    preds2 = [
        {"label": "pallet", "xyxy": [0.1, 0.0, 0.5, 0.5], "track_id": "1", "confidence": 0.9},
        {"label": "pallet", "xyxy": [0.0, 0.0, 0.3, 0.5], "track_id": "2", "confidence": 0.8},
    ]
    matches2, unmatched2 = match_frame_bipartite(gt2, preds2, iou_threshold=0.3)
    assert len(matches2) == 2
    assert matches2[0][0] == 1
    assert matches2[1][0] == 0
    assert unmatched2 == []


def test_evaluate_recording_reports_aba_flips_and_id_switches() -> None:
    rec = {
        "id": "synthetic",
        "is_development_crop": False,
        "threshold": 0.2,
        "frames": [
            {"frame_index": 0, "seconds": 0.0, "objects": [{"object_id": "p1", "label": "forklift", "xyxy": [0.1, 0.1, 0.3, 0.3], "visibility": "visible"}]},
            {"frame_index": 5, "seconds": 0.2, "objects": [{"object_id": "p1", "label": "forklift", "xyxy": [0.1, 0.1, 0.3, 0.3], "visibility": "visible"}]},
            {"frame_index": 10, "seconds": 0.4, "objects": [{"object_id": "p1", "label": "forklift", "xyxy": [0.1, 0.1, 0.3, 0.3], "visibility": "visible"}]},
        ],
    }
    replay = {
        "sampled": 3,
        "p95_ms": 10.0,
        "frames": [
            {"frame_index": 0, "seconds": 0.0, "objects": [{"label": "forklift", "xyxy": [0.1, 0.1, 0.3, 0.3], "track_id": "1", "confidence": 0.8}]},
            {"frame_index": 5, "seconds": 0.2, "objects": [{"label": "pallet_truck", "xyxy": [0.1, 0.1, 0.3, 0.3], "track_id": "2", "confidence": 0.5}]},
            {"frame_index": 10, "seconds": 0.4, "objects": [{"label": "forklift", "xyxy": [0.1, 0.1, 0.3, 0.3], "track_id": "1", "confidence": 0.8}]},
        ],
    }
    rep = evaluate_recording(rec, replay)
    assert rep["total_id_switches_on_refs"] == 2
    assert rep["spatial_matches"] == 3
    assert rep["correct_class_matches"] == 2
