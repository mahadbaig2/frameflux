"""Unit tests for K.1 (Warehouse_027) held-out input, lineage, and detector readiness validator."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

from backend.app.streams.zones import compute_geometry_sha256
from scripts.warehouse.validate_k1_heldout_inputs import (
    validate_detector_readiness,
    validate_k1_heldout_manifest,
)

SPLITS_PATH = Path("ml/datasets/manifests/splits.json")
TAXONOMY_PATH = Path("ml/configs/taxonomy.yaml")


def _make_zone(zone_id: str = "z-dock", revision: int = 1) -> dict:
    points = [
        {"x": 0.1, "y": 0.2},
        {"x": 0.6, "y": 0.2},
        {"x": 0.6, "y": 0.8},
        {"x": 0.1, "y": 0.8},
    ]
    gsha = compute_geometry_sha256(
        kind="loading_bay",
        points=points,
        classes=["forklift", "pallet"],
        min_dwell_ms=200,
        confirm_samples=2,
        anchor_policy="bottom_center",
        boundary_policy="inclusive",
        enabled=True,
    )
    return {
        "zone_id": zone_id,
        "name": "Dock Zone",
        "kind": "loading_bay",
        "revision": revision,
        "geometry_sha256": gsha,
        "points": points,
        "classes": ["forklift", "pallet"],
        "min_dwell_ms": 200,
        "confirm_samples": 2,
        "anchor_policy": "bottom_center",
        "boundary_policy": "inclusive",
        "enabled": True,
    }


def _make_k1_packet(
    *,
    reviewed: bool | None = True,
    split: str = "test",
    recording_group: str = "grp_smartspaces_027",
    source_sha256: str = "7a56955a524e8454ba63df4878a1634fba6f8f59a6136fce9b7a35c2b54a8caa",
) -> dict:
    start = datetime(2026, 12, 24, 10, 0, 0, tzinfo=UTC)
    origin_pts_us = 3_000_000
    frames = []
    for idx in range(3):
        offset_us = idx * 200_000
        frames.append(
            {
                "frame_index": idx,
                "source_pts_us": origin_pts_us + offset_us,
                "recording_offset_us": offset_us,
                "capture_at": (start + timedelta(microseconds=offset_us)).isoformat(),
                "coverage_state": "covered",
                "annotations": [
                    {
                        "track_id": "k1-forklift-1",
                        "label": "forklift",
                        "bbox_xyxy": [0.2, 0.3, 0.4, 0.6],
                        "visibility": "visible",
                    }
                ],
            }
        )
    seq: dict = {
        "schema_version": 1,
        "annotation_revision": "human-review-ml3-v1@abc123def456",
        "split": split,
        "recording_group": recording_group,
        "source_id": "11111111-1111-4111-8111-111111111027",
        "recording_id": "22222222-2222-4222-8222-222222222027",
        "epoch_id": "33333333-3333-4333-8333-333333333027",
        "source_sha256": source_sha256,
        "clock_quality": "declared_file_origin",
        "capture_start_utc": start.isoformat(),
        "origin_pts_us": origin_pts_us,
        "duration_us": 60_000_000,
        "fps": 30.0,
        "width": 1920,
        "height": 1080,
        "zones": [_make_zone("z-dock", revision=2)],
        "excluded_intervals": [
            {"start_offset_us": 500_000, "end_offset_us": 700_000, "reason": "ambiguous_occlusion"}
        ],
        "frames": frames,
        "events": [
            {
                "event_id": "ev-k1-1",
                "event_type": "object_entered_zone",
                "track_id": "k1-forklift-1",
                "object_class": "forklift",
                "zone_id": "z-dock",
                "geometry_revision": 2,
                "source_pts_us": origin_pts_us + 200_000,
                "recording_offset_us": 200_000,
                "capture_at": (start + timedelta(microseconds=200_000)).isoformat(),
                "tolerance_us": 1_000_000,
                "initial_occupancy": False,
            }
        ],
    }
    packet: dict = {
        "schema_version": 1,
        "contract": "ml6_sequence_v1",
        "annotation_revision": "human-review-ml3-v1@abc123def456",
        "split_manifest_version": "2.0.0",
        "sequences": [seq],
    }
    if reviewed is not None:
        packet["reviewed"] = reviewed
    return packet


def test_k1_validator_accepts_valid_warehouse_027_shaped_packet() -> None:
    splits = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    taxonomy = yaml.safe_load(TAXONOMY_PATH.read_text(encoding="utf-8"))
    allowed = frozenset({c["name"] for c in taxonomy["canonical_classes"]} | {"ignore"})

    packet = _make_k1_packet(reviewed=True)
    report = validate_k1_heldout_manifest(
        packet,
        allowed_labels=allowed,
        splits_manifest=splits,
    )
    assert report["valid"] is True
    assert report["sequence_count"] == 1
    assert report["error_count"] == 0
    assert report["recording_ids"] == ["22222222-2222-4222-8222-222222222027"]


def test_k1_validator_rejects_unreviewed_or_missing_annotation_revision() -> None:
    for bad_reviewed in (False, None, "true"):
        packet = _make_k1_packet(reviewed=bad_reviewed)  # type: ignore[arg-type]
        rep = validate_k1_heldout_manifest(packet)
        assert rep["valid"] is False
        reasons = {e["reason"] for e in rep["errors"]}
        assert "unreviewed_annotations" in reasons

    packet_no_rev = _make_k1_packet(reviewed=True)
    packet_no_rev["annotation_revision"] = ""
    packet_no_rev["sequences"][0]["annotation_revision"] = ""
    rep_rev = validate_k1_heldout_manifest(packet_no_rev)
    assert rep_rev["valid"] is False
    assert "missing_annotation_revision" in {e["reason"] for e in rep_rev["errors"]}


def test_k1_validator_rejects_train_val_leakage_and_warehouse_026_companions() -> None:
    splits = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))

    # 1. Existing val group & Warehouse_017/022 train groups
    for bad_group in ("grp_smartspaces_026_cam0", "grp_smartspaces_017", "grp_smartspaces_022", "grp_taltech_cam1"):
        packet = _make_k1_packet(recording_group=bad_group)
        rep = validate_k1_heldout_manifest(packet, splits_manifest=splits)
        assert rep["valid"] is False
        reasons = {e["reason"] for e in rep["errors"]}
        assert "disallowed_non_test_group" in reasons

    # 2. Facility token leakage in metadata
    packet_fac = _make_k1_packet(recording_group="grp_custom_eval")
    packet_fac["sequences"][0]["source_uri"] = "hf://SmartSpaces/Warehouse_022/Camera_0000.mp4"
    rep_fac = validate_k1_heldout_manifest(packet_fac, splits_manifest=splits)
    assert rep_fac["valid"] is False
    assert "disallowed_facility_leakage" in {e["reason"] for e in rep_fac["errors"]}

    # 3. Warehouse_026 companion camera SHA-256 leakage
    packet_sha = _make_k1_packet(
        source_sha256="dd37e801" + "0" * 56,
    )
    rep_sha = validate_k1_heldout_manifest(packet_sha, splits_manifest=splits)
    assert rep_sha["valid"] is False
    assert "source_sha256_split_leakage" in {e["reason"] for e in rep_sha["errors"]}

    # 4. Non-test split
    packet_val = _make_k1_packet(split="val")
    rep_val = validate_k1_heldout_manifest(packet_val, splits_manifest=splits)
    assert rep_val["valid"] is False
    assert "invalid_heldout_split" in {e["reason"] for e in rep_val["errors"]}


def test_k1_validator_rejects_ct25_augmentation_sibling_leakage() -> None:
    splits_with_ct25 = {
        "splits": {
            "train": {"recording_groups": ["grp_smartspaces_020"], "fixture_ids": ["Warehouse_020"]},
            "test": {"recording_groups": [], "fixture_ids": []},
        }
    }
    packet = _make_k1_packet(recording_group="grp_smartspaces_021")
    packet["sequences"][0]["source_uri"] = "hf://SmartSpaces/Warehouse_021/Camera_0000.mp4"
    rep = validate_k1_heldout_manifest(packet, splits_manifest=splits_with_ct25)
    assert rep["valid"] is False
    assert "ct25_augmentation_sibling_leakage" in {e["reason"] for e in rep["errors"]}


def test_k1_validator_rejects_lineage_timestamp_geometry_and_excluded_errors() -> None:
    packet = _make_k1_packet()
    seq = packet["sequences"][0]
    seq["recording_id"] = "not-a-uuid"
    seq["frames"][1]["source_pts_us"] = 999  # breaks source_pts_us == origin_pts_us + offset_us
    seq["zones"][0]["geometry_sha256"] = "0" * 64  # mismatch with zone points
    seq["excluded_intervals"] = [
        {"start_offset_us": 100, "end_offset_us": 200, "reason": "bad_reason"}
    ]
    rep = validate_k1_heldout_manifest(packet)
    assert rep["valid"] is False
    reasons = {e["reason"] for e in rep["errors"]}
    assert {
        "invalid_lineage_uuid",
        "source_us_offset_mismatch",
        "geometry_sha256_mismatch",
        "invalid_excluded_interval_reason",
    }.issubset(reasons)


def test_detector_readiness_checks_release_id_checksum_and_quarantine(tmp_path: Path) -> None:
    weights_file = tmp_path / "candidate.onnx"
    weights_file.write_bytes(b"frozen-candidate-weights-v1")
    weights_sha = hashlib.sha256(weights_file.read_bytes()).hexdigest()

    release_manifest = {
        "release_id": "frameflux-detector-ml5-v1",
        "champion": {
            "model_id": "rfdetr-nano-warehouse",
            "approval_status": "approved_ml5_candidate",
            "license": "Apache-2.0",
            "artifacts": {
                "weights": {"path": "candidate.onnx", "sha256": weights_sha},
            },
        },
        "quarantined_benchmark_only": {
            "model_id": "warehouse-loco",
            "approval_status": "benchmark_only_quarantined_for_commercial_distribution",
            "license": "AGPL-3.0",
            "artifacts": {
                "weights": {"path": ".models/warehouse/loco.onnx", "sha256": "a" * 64},
            },
        },
    }

    preds = {
        "22222222-2222-4222-8222-222222222027": {
            "detector_release_id": "frameflux-detector-ml5-v1",
            "tracker_config_hash": "d141b7cecb602441fd5791b0c3f72c2846336c66fef8a45b673a15157ab1e552",
            "frames": [],
            "events": [],
        }
    }

    ok = validate_detector_readiness(
        release_manifest,
        candidate_section="champion",
        repo_root=tmp_path,
        predictions_by_recording=preds,
        expected_recording_ids=["22222222-2222-4222-8222-222222222027"],
    )
    assert ok["ready"] is True
    assert ok["verified_checksums"]["weights"] == weights_sha

    # Quarantined AGPL candidate must be rejected
    quar = validate_detector_readiness(
        release_manifest,
        candidate_section="quarantined_benchmark_only",
        repo_root=tmp_path,
    )
    assert quar["valid"] is False
    assert "quarantined_detector_candidate" in {e["reason"] for e in quar["errors"]}

    # Checksum mismatch must be rejected
    bad_manifest = json.loads(json.dumps(release_manifest))
    bad_manifest["champion"]["artifacts"]["weights"]["sha256"] = "f" * 64
    bad_chk = validate_detector_readiness(
        bad_manifest,
        candidate_section="champion",
        repo_root=tmp_path,
    )
    assert bad_chk["valid"] is False
    assert "artifact_checksum_mismatch" in {e["reason"] for e in bad_chk["errors"]}
