"""Contract validation tests for the ML.6 dense trajectory & zone-event label packet."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from backend.app.streams.zones import compute_geometry_sha256

PACKET_PATH = Path("ml/datasets/labels/ml6_dense_packet_v1.json")
SPLITS_PATH = Path("ml/datasets/manifests/splits.json")
TAXONOMY_PATH = Path("ml/configs/taxonomy.yaml")


def test_ml6_dense_packet_conforms_to_contract_and_splits() -> None:
    packet = json.loads(PACKET_PATH.read_text(encoding="utf-8"))
    splits = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    taxonomy = yaml.safe_load(TAXONOMY_PATH.read_text(encoding="utf-8"))

    assert packet["schema_version"] == 1
    assert packet["contract"] == "ml6_sequence_v1"
    assert packet["held_out_test_cameras"] == 0
    assert splits["splits"]["test"]["fixture_count"] == 0

    allowed_labels = {c["name"] for c in taxonomy["canonical_classes"]} | {"ignore"}
    group_to_split: dict[str, str] = {}
    for split_name, info in splits["splits"].items():
        for grp in info["recording_groups"]:
            assert grp not in group_to_split
            group_to_split[grp] = split_name

    seen_splits: set[str] = set()
    for seq in packet["sequences"]:
        assert seq["schema_version"] == 1
        assert seq["annotation_revision"] == packet["annotation_revision"]
        assert seq["split"] != "test"
        assert group_to_split[seq["recording_group"]] == seq["split"]
        seen_splits.add(seq["split"])
        assert seq["clock_quality"] in {
            "declared_file_origin",
            "synchronized_camera",
            "synthetic_replay",
            "receiver_estimate",
        }

        capture_start = datetime.fromisoformat(seq["capture_start_utc"])
        duration_us = seq["duration_us"]
        assert duration_us > 0

        # 1. Timestamp consistency & monotonic frames
        prev_idx = -1
        prev_off = -1
        for frame in seq["frames"]:
            assert frame["frame_index"] > prev_idx
            assert frame["offset_us"] > prev_off
            assert 0 <= frame["offset_us"] < duration_us
            assert frame["pts_us"] == seq["origin_pts_us"] + frame["offset_us"]
            expected_utc = capture_start + timedelta(microseconds=frame["offset_us"])
            assert datetime.fromisoformat(frame["capture_at_utc"]) == expected_utc
            assert frame["coverage_state"] in {"covered", "gap", "excluded"}

            # 3. Taxonomy & boxes
            for ann in frame["annotations"]:
                assert ann["label"] in allowed_labels
                x1, y1, x2, y2 = ann["bbox_xyxy"]
                assert 0.0 <= x1 < x2 <= 1.0
                assert 0.0 <= y1 < y2 <= 1.0
                assert ann["visibility"] in {"visible", "partially_occluded", "occluded", "edge_cropped"}

            prev_idx = frame["frame_index"]
            prev_off = frame["offset_us"]

        # 2. Geometry linkage
        zone_map: dict[tuple[str, int], dict] = {}
        for z in seq["zones"]:
            expected_sha = compute_geometry_sha256(
                kind=z["kind"],
                points=z["points"],
                classes=z["classes"],
                min_dwell_ms=z["min_dwell_ms"],
                confirm_samples=z["confirm_samples"],
                anchor_policy=z["anchor_policy"],
                boundary_policy=z["boundary_policy"],
                enabled=z["enabled"],
            )
            assert z["geometry_sha256"] == expected_sha
            zone_map[(z["zone_id"], z["revision"])] = z

        for ev in seq["events"]:
            assert (ev["zone_id"], ev["geometry_revision"]) in zone_map
            assert ev["event_type"] in {"object_entered_zone", "object_exited_zone"}
            assert ev["object_class"] in allowed_labels
            assert 0 <= ev["offset_us"] < duration_us
            assert datetime.fromisoformat(ev["capture_at_utc"]) == capture_start + timedelta(microseconds=ev["offset_us"])
            assert ev["tolerance_us"] == 1_000_000
            assert isinstance(ev["initial_occupancy"], bool)

        for ex in seq["excluded_intervals"]:
            assert 0 <= ex["start_offset_us"] < ex["end_offset_us"] <= duration_us
            assert ex["reason"] in {"ambiguous_occlusion", "corrupt_frame", "privacy_mask", "archive_gap"}

    assert seen_splits == {"dev", "val", "synthetic_mechanics"}
