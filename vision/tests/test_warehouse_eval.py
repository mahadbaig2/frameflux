"""Unit tests for warehouse_eval bipartite matching and adjacent transition counters."""
from __future__ import annotations

import math

import pytest

from benchmarks.warehouse_eval import (
    count_adjacent_transitions,
    evaluate_ml6_manifest,
    evaluate_ml6_sequence,
    evaluate_recording,
    match_frame_bipartite,
)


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


def _make_ml6_seq(
    *,
    num_frames: int = 4,
    step_us: int = 200_000,
    origin_pts_us: int = 5_000_000,
    split: str = "val",
    recording_group: str = "grp_smartspaces_026_cam0",
    excluded_intervals: list[dict] | None = None,
    events: list[dict] | None = None,
) -> dict:
    from datetime import UTC, datetime, timedelta

    start = datetime(2026, 12, 21, 0, 0, 0, tzinfo=UTC)
    frames = []
    for i in range(num_frames):
        offset = i * step_us
        frames.append(
            {
                "frame_index": i,
                "pts_us": origin_pts_us + offset,
                "offset_us": offset,
                "capture_at_utc": (start + timedelta(microseconds=offset)).isoformat(),
                "coverage_state": "covered",
                "annotations": [
                    {
                        "track_id": "gt-1",
                        "label": "forklift",
                        "bbox_xyxy": [0.1, 0.2, 0.3, 0.4],
                        "visibility": "visible",
                    }
                ],
            }
        )
    return {
        "schema_version": 1,
        "annotation_revision": "cvat-ml3-v1@test1234",
        "split": split,
        "recording_group": recording_group,
        "source_id": "11111111-1111-4111-8111-111111111111",
        "recording_id": "22222222-2222-4222-8222-222222222222",
        "epoch_id": "33333333-3333-4333-8333-333333333333",
        "clock_quality": "declared_file_origin",
        "capture_start_utc": start.isoformat(),
        "origin_pts_us": origin_pts_us,
        "duration_us": num_frames * step_us + 2_000_000,
        "fps": 5.0,
        "width": 1920,
        "height": 1080,
        "zones": [
            {"zone_id": "z-dock", "revision": 2, "geometry_sha256": "deadbeef"},
            {"zone_id": "line-aisle", "revision": 1, "geometry_sha256": "cafebabe"},
        ],
        "excluded_intervals": excluded_intervals or [],
        "frames": frames,
        "events": events or [],
    }


def _make_preds_from_seq(
    seq: dict,
    *,
    track_id_fn=None,
    drop_frames: set[int] | None = None,
    events: list[dict] | None = None,
) -> dict:
    from datetime import timedelta

    start_iso = seq["capture_start_utc"]
    from datetime import datetime

    start = datetime.fromisoformat(start_iso)
    origin = seq.get("origin_pts_us", 0)
    pred_frames = []
    for idx, fr in enumerate(seq["frames"]):
        if drop_frames and idx in drop_frames:
            continue
        offset = fr["offset_us"]
        objs = []
        for ann in fr["annotations"]:
            tid = track_id_fn(idx, ann) if track_id_fn else "pred-1"
            if tid is None:
                continue
            objs.append(
                {
                    "track_id": tid,
                    "label": ann["label"],
                    "xyxy": list(ann["bbox_xyxy"]),
                }
            )
        pred_frames.append(
            {
                "frame_index": fr["frame_index"],
                "source_us": origin + offset,
                "recording_offset_us": offset,
                "capture_at": (start + timedelta(microseconds=offset)).isoformat(),
                "objects": objs,
            }
        )
    return {"frames": pred_frames, "events": events or []}


def test_ml6_perfect_tracking_and_zone_events_with_nonzero_origin_pts() -> None:
    events_gt = [
        {
            "event_id": "ev-enter",
            "event_type": "object_entered_zone",
            "track_id": "gt-1",
            "object_class": "forklift",
            "zone_id": "z-dock",
            "geometry_revision": 2,
            "offset_us": 200_000,
            "capture_at_utc": "2026-12-21T00:00:00.200000+00:00",
            "tolerance_us": 1_000_000,
            "initial_occupancy": False,
        },
        {
            "event_id": "ev-line",
            "event_type": "object_crossed_line",
            "track_id": "gt-1",
            "object_class": "forklift",
            "zone_id": "line-aisle",
            "geometry_revision": 1,
            "offset_us": 600_000,
            "capture_at_utc": "2026-12-21T00:00:00.600000+00:00",
            "tolerance_us": 1_000_000,
            "initial_occupancy": False,
        },
        {
            "event_id": "ev-exit",
            "event_type": "object_exited_zone",
            "track_id": "gt-1",
            "object_class": "forklift",
            "zone_id": "z-dock",
            "geometry_revision": 2,
            "offset_us": 1_000_000,
            "capture_at_utc": "2026-12-21T00:00:01+00:00",
            "tolerance_us": 1_000_000,
            "initial_occupancy": False,
        },
    ]
    seq = _make_ml6_seq(num_frames=4, origin_pts_us=5_000_000, events=events_gt)
    pred_events = [
        {
            "event_id": "p-1",
            "event_type": "object_entered_zone",
            "object_class": "forklift",
            "geometry_id": "z-dock",
            "geometry_revision": 2,
            "source_us": 5_000_000 + 450_000,
            "recording_offset_us": 450_000,
        },
        {
            "event_id": "p-2",
            "event_type": "object_crossed_line",
            "object_class": "forklift",
            "geometry_id": "line-aisle",
            "geometry_revision": 1,
            "recording_offset_us": 1_600_000,  # exact +1.0 s boundary
        },
        {
            "event_id": "p-3",
            "event_type": "object_exited_zone",
            "object_class": "forklift",
            "geometry_id": "z-dock",
            "geometry_revision": 2,
            "capture_at": "2026-12-21T00:00:00.800000+00:00",  # -200 ms
        },
    ]
    preds = _make_preds_from_seq(seq, events=pred_events)
    rep = evaluate_ml6_sequence(seq, preds, strict=True)
    assert rep["valid"] is True
    assert rep["tracking"]["idf1"] == 1.0
    assert rep["tracking"]["hota"] == 1.0
    assert rep["tracking"]["det_a"] == 1.0
    assert rep["tracking"]["ass_a"] == 1.0
    assert rep["tracking"]["loc_a"] == 1.0
    assert rep["tracking"]["id_switches"] == 0
    assert rep["events"]["tp"] == 3
    assert rep["events"]["fp"] == 0
    assert rep["events"]["fn"] == 0
    assert rep["events"]["precision"] == 1.0
    assert rep["events"]["recall"] == 1.0


def test_ml6_identity_switch_and_missed_tracks() -> None:
    # 4 frames, ID switch at frame 2: pred-1 on [0,1], pred-2 on [2,3]
    seq = _make_ml6_seq(num_frames=4)
    preds_sw = _make_preds_from_seq(
        seq, track_id_fn=lambda idx, _ann: "pred-1" if idx < 2 else "pred-2"
    )
    rep_sw = evaluate_ml6_sequence(seq, preds_sw, strict=True)
    tr = rep_sw["tracking"]
    assert tr["idtp"] == 2
    assert tr["idfp"] == 2
    assert tr["idfn"] == 2
    assert tr["idf1"] == pytest.approx(0.5)
    assert tr["id_switches"] == 1
    assert tr["det_a"] == pytest.approx(1.0)
    assert tr["ass_a"] == pytest.approx(0.5)
    assert tr["loc_a"] == pytest.approx(1.0)
    assert tr["hota"] == pytest.approx(math.sqrt(0.5), rel=1e-5)

    # Missed track on frame 1 (gap -> fragmentation=1, 3/4 detections)
    preds_miss = _make_preds_from_seq(seq, drop_frames={1})
    rep_miss = evaluate_ml6_sequence(seq, preds_miss, strict=True)
    tr_m = rep_miss["tracking"]
    assert tr_m["idtp"] == 3
    assert tr_m["idfn"] == 1
    assert tr_m["idfp"] == 0
    assert tr_m["idf1"] == pytest.approx(6 / 7, rel=1e-5)
    assert tr_m["fragmentations"] == 1
    assert tr_m["det_a"] == pytest.approx(0.75)
    assert tr_m["ass_a"] == pytest.approx(0.75)
    assert tr_m["hota"] == pytest.approx(0.75)


def test_ml6_duplicate_crossings_initial_occupancy_and_tolerance_boundary() -> None:
    events_gt = [
        {
            "event_id": "ev-init-occ",
            "event_type": "object_entered_zone",
            "track_id": "gt-1",
            "object_class": "forklift",
            "zone_id": "z-dock",
            "geometry_revision": 2,
            "offset_us": 0,
            "capture_at_utc": "2026-12-21T00:00:00+00:00",
            "tolerance_us": 1_000_000,
            "initial_occupancy": True,  # excluded from TP/FN denominator
        },
        {
            "event_id": "ev-cross",
            "event_type": "object_crossed_line",
            "track_id": "gt-1",
            "object_class": "forklift",
            "zone_id": "line-aisle",
            "geometry_revision": 1,
            "offset_us": 1_000_000,
            "capture_at_utc": "2026-12-21T00:00:01+00:00",
            "tolerance_us": 1_000_000,
            "initial_occupancy": False,
        },
    ]
    seq = _make_ml6_seq(num_frames=4, events=events_gt)
    pred_events = [
        {
            "event_id": "p-dup-1",
            "event_type": "object_crossed_line",
            "object_class": "forklift",
            "geometry_id": "line-aisle",
            "geometry_revision": 1,
            "recording_offset_us": 1_050_000,
        },
        {
            "event_id": "p-dup-2",
            "event_type": "object_crossed_line",
            "object_class": "forklift",
            "geometry_id": "line-aisle",
            "geometry_revision": 1,
            "recording_offset_us": 1_200_000,
        },
    ]
    preds = _make_preds_from_seq(seq, events=pred_events)
    rep = evaluate_ml6_sequence(seq, preds, strict=True)
    ev = rep["events"]
    assert ev["initial_occupancy_excluded_count"] == 1
    assert ev["tp"] == 1
    assert ev["fp"] == 1
    assert ev["fn"] == 0
    assert ev["precision"] == pytest.approx(0.5)
    assert ev["recall"] == pytest.approx(1.0)
    assert ev["duplicate_crossing_fp_count"] == 1


def test_ml6_excluded_intervals_and_ignore_mask_fp_and_fn() -> None:
    events_gt = [
        {
            "event_id": "ev-in-excluded",
            "event_type": "object_entered_zone",
            "track_id": "gt-1",
            "object_class": "forklift",
            "zone_id": "z-dock",
            "geometry_revision": 2,
            "offset_us": 400_000,  # inside [200_000, 600_000)
            "capture_at_utc": "2026-12-21T00:00:00.400000+00:00",
            "tolerance_us": 1_000_000,
            "initial_occupancy": False,
        }
    ]
    seq = _make_ml6_seq(
        num_frames=4,
        excluded_intervals=[
            {"start_offset_us": 200_000, "end_offset_us": 600_000, "reason": "ambiguous_occlusion"}
        ],
        events=events_gt,
    )
    # Mark frame 3 GT as occluded_full (ignore) and predict an extra box there: should not count as FP
    seq["frames"][3]["annotations"][0]["visibility"] = "occluded_full"
    preds = _make_preds_from_seq(seq, drop_frames={1, 2})
    # Add a pred event inside excluded interval: must also be masked
    preds["events"] = [
        {
            "event_id": "p-excl",
            "event_type": "object_entered_zone",
            "object_class": "forklift",
            "geometry_id": "z-dock",
            "geometry_revision": 2,
            "recording_offset_us": 500_000,
        }
    ]
    rep = evaluate_ml6_sequence(seq, preds, strict=True)
    assert rep["counts"]["excluded_frames"] == 2
    assert rep["counts"]["evaluated_frames"] == 2
    assert rep["tracking"]["idtp"] == 1
    assert rep["tracking"]["idfp"] == 0
    assert rep["tracking"]["idfn"] == 0
    assert rep["tracking"]["ignored_pred_detections"] == 1
    assert rep["tracking"]["idf1"] == 1.0
    assert rep["events"]["excluded_events_count"] == 2
    assert rep["events"]["tp"] == 0
    assert rep["events"]["fp"] == 0
    assert rep["events"]["fn"] == 0


def test_ml6_geometry_revision_mismatch_rejected_from_tp() -> None:
    events_gt = [
        {
            "event_id": "ev-1",
            "event_type": "object_entered_zone",
            "track_id": "gt-1",
            "object_class": "forklift",
            "zone_id": "z-dock",
            "geometry_revision": 2,
            "offset_us": 200_000,
            "capture_at_utc": "2026-12-21T00:00:00.200000+00:00",
            "tolerance_us": 1_000_000,
            "initial_occupancy": False,
        }
    ]
    seq = _make_ml6_seq(num_frames=4, events=events_gt)
    preds = _make_preds_from_seq(
        seq,
        events=[
            {
                "event_id": "p-wrong-rev",
                "event_type": "object_entered_zone",
                "object_class": "forklift",
                "geometry_id": "z-dock",
                "geometry_revision": 1,  # stale revision
                "recording_offset_us": 250_000,
            }
        ],
    )
    rep = evaluate_ml6_sequence(seq, preds, strict=True)
    assert rep["events"]["tp"] == 0
    assert rep["events"]["fp"] == 1
    assert rep["events"]["fn"] == 1
    assert rep["events"]["geometry_revision_mismatch_count"] == 1


def test_ml6_invalid_timestamp_basis_reported_without_silent_drops() -> None:
    seq = _make_ml6_seq(num_frames=3)
    # Break GT frame 1 capture_at_utc and pred frame 2 source_us vs recording_offset_us
    seq["frames"][1]["capture_at_utc"] = "2026-12-21T00:00:09+00:00"
    preds = _make_preds_from_seq(seq)
    preds["frames"][2]["source_us"] = 999  # conflicts with recording_offset_us + origin_pts_us
    preds["events"] = [
        {
            "event_id": "p-bad-ts",
            "event_type": "object_entered_zone",
            "object_class": "forklift",
            "geometry_id": "z-dock",
            "geometry_revision": 2,
            # missing all timestamp fields
        }
    ]
    rep = evaluate_ml6_sequence(seq, preds, strict=False)
    assert rep["valid"] is False
    reasons = {err["reason"] for err in rep["invalid_samples"]}
    assert "capture_at_offset_mismatch" in reasons
    assert "source_us_offset_mismatch" in reasons
    assert "missing_timestamp_basis" in reasons
    assert rep["invalid_sample_count"] == len(rep["invalid_samples"]) == 3

    with pytest.raises(ValueError, match=r"ML\.6 sequence validation failed"):
        evaluate_ml6_sequence(seq, preds, strict=True)


def test_ml6_manifest_keeps_splits_strictly_separate() -> None:
    seq_dev = _make_ml6_seq(num_frames=2, split="dev", recording_group="grp_taltech_cam1")
    seq_dev["recording_id"] = "aaaa1111-1111-4111-8111-111111111111"
    seq_val = _make_ml6_seq(num_frames=2, split="val", recording_group="grp_smartspaces_026_cam0")
    seq_test = _make_ml6_seq(num_frames=2, split="test", recording_group="grp_k1_heldout_cam0")
    seq_test["recording_id"] = "cccc1111-1111-4111-8111-111111111111"
    seq_mech = _make_ml6_seq(
        num_frames=2, split="synthetic_mechanics", recording_group="grp_synthetic_marker"
    )
    seq_mech["recording_id"] = "bbbb1111-1111-4111-8111-111111111111"
    preds = {
        seq_dev["recording_id"]: _make_preds_from_seq(seq_dev),
        seq_val["recording_id"]: _make_preds_from_seq(seq_val, drop_frames={1}),
        seq_test["recording_id"]: _make_preds_from_seq(seq_test),
        seq_mech["recording_id"]: _make_preds_from_seq(seq_mech),
    }
    report = evaluate_ml6_manifest([seq_dev, seq_val, seq_test, seq_mech], preds, strict=True)
    assert set(report["splits"].keys()) == {"dev", "val", "test", "synthetic_mechanics"}
    assert report["duplicate_recording_ids"] == []
    assert report["missing_prediction_recording_ids"] == []
    assert report["splits"]["dev"]["tracking"]["idf1"] == 1.0
    assert report["splits"]["val"]["tracking"]["idf1"] < 1.0
    assert report["splits"]["test"]["tracking"]["idf1"] == 1.0
    assert report["splits"]["synthetic_mechanics"]["tracking"]["idf1"] == 1.0


def test_ml6_flags_missing_invalid_and_duplicate_inputs() -> None:
    # 1. Missing lineage IDs, invalid taxonomy/bbox/clock_quality, duplicate zone_id/event_id
    bad_seq = _make_ml6_seq(num_frames=2)
    bad_seq["recording_id"] = ""
    bad_seq["clock_quality"] = "unknown"
    bad_seq["zones"].append({"zone_id": "z-dock", "revision": 2, "geometry_sha256": "deadbeef"})
    bad_seq["frames"][0]["annotations"][0]["label"] = "not_in_taxonomy"
    bad_seq["frames"][1]["annotations"][0]["bbox_xyxy"] = [0.5, 0.5, 0.2, 0.8]
    bad_seq["events"] = [
        {
            "event_id": "ev-dup",
            "event_type": "object_entered_zone",
            "track_id": "gt-1",
            "object_class": "forklift",
            "zone_id": "z-dock",
            "geometry_revision": 2,
            "offset_us": 0,
            "capture_at_utc": "2026-12-21T00:00:00+00:00",
        },
        {
            "event_id": "ev-dup",
            "event_type": "object_exited_zone",
            "track_id": "gt-1",
            "object_class": "forklift",
            "zone_id": "z-dock",
            "geometry_revision": 2,
            "offset_us": 200_000,
            "capture_at_utc": "2026-12-21T00:00:00.200000+00:00",
        },
    ]
    preds = _make_preds_from_seq(bad_seq)
    # Duplicate predicted frame at same offset_us
    preds["frames"].append(dict(preds["frames"][0]))
    rep = evaluate_ml6_sequence(bad_seq, preds, strict=False)
    assert rep["valid"] is False
    reasons = {err["reason"] for err in rep["invalid_samples"]}
    assert {
        "missing_lineage_id",
        "invalid_clock_quality",
        "duplicate_zone_id",
        "invalid_label",
        "invalid_bbox_xyxy",
        "duplicate_event_id",
        "duplicate_pred_frame_offset",
    }.issubset(reasons)

    # 2. Duplicate recording_id and missing predictions in manifest
    seq_a = _make_ml6_seq(num_frames=2, split="val", recording_group="grp_smartspaces_026_cam0")
    seq_b = _make_ml6_seq(num_frames=2, split="dev", recording_group="grp_taltech_cam1")
    seq_b["recording_id"] = "dddd1111-1111-4111-8111-111111111111"
    manifest_rep = evaluate_ml6_manifest(
        [seq_a, seq_a, seq_b],
        {seq_a["recording_id"]: _make_preds_from_seq(seq_a)},
        strict=False,
    )
    assert manifest_rep["duplicate_recording_ids"] == [seq_a["recording_id"]]
    assert manifest_rep["missing_prediction_recording_ids"] == [seq_b["recording_id"]]

    with pytest.raises(ValueError, match="Duplicate recording_id"):
        evaluate_ml6_manifest(
            [seq_a, seq_a],
            {seq_a["recording_id"]: _make_preds_from_seq(seq_a)},
            strict=True,
        )

    with pytest.raises(ValueError, match="Missing predictions"):
        evaluate_ml6_manifest(
            [seq_a, seq_b],
            {seq_a["recording_id"]: _make_preds_from_seq(seq_a)},
            strict=True,
        )
