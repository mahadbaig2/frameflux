"""Tests for K.1 (Warehouse_027) pilot preparation and CVAT <-> ml6_sequence_v1 roundtrip."""
from __future__ import annotations

import json
from pathlib import Path

from benchmarks.warehouse_eval import load_canonical_labels, load_split_manifest
from scripts.warehouse.cvat_k1_heldout_roundtrip import (
    DEFAULT_REVIEW_PACKET_PATH,
    map_cvat_export_to_ml6,
    merge_ml6_batches,
    prepare_packet_batches,
    prepare_pilot_manifest,
    verify_review_packet,
)
from scripts.warehouse.validate_k1_heldout_inputs import validate_k1_heldout_manifest


def test_verify_warehouse027_review_packet_metadata_and_lineage() -> None:
    report = verify_review_packet(DEFAULT_REVIEW_PACKET_PATH)
    assert report["valid"] is True
    assert report["errors"] == []
    assert report["sequence_count"] == 2
    assert report["review_status"] == "pending_human_review"
    assert [s["frame_count"] for s in report["sequences"]] == [150, 150]


def test_cvat_xml_roundtrip_preserves_lineage_tracks_visibility_zones_and_excluded(
    tmp_path: Path,
) -> None:
    pilot = prepare_pilot_manifest(DEFAULT_REVIEW_PACKET_PATH, frames_per_sequence=12)
    assert pilot["total_pilot_frames"] == 24
    assert len(pilot["sequences"]) == 2

    seq0 = pilot["sequences"][0]
    zone_id = seq0["zones"][0]["zone_id"]
    geom_rev = seq0["zones"][0]["revision"]
    # Frame 10 in pilot is the penultimate frame (reserved in excluded_intervals)
    excl_cvat_idx = seq0["frames"][-2]["cvat_frame_index"]
    assert seq0["excluded_intervals"][0]["reason"] == "ambiguous_occlusion"

    xml_path = tmp_path / "cvat_export.xml"
    xml_path.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<annotations>
  <version>1.1</version>
  <track id="0" label="forklift">
    <box frame="0" outside="0" occluded="0" xtl="192.0" ytl="216.0" xbr="576.0" ybr="648.0">
      <attribute name="track_id">k1-forklift-1</attribute>
      <attribute name="visibility">visible</attribute>
      <attribute name="zone_event">object_entered_zone</attribute>
      <attribute name="zone_id">{zone_id}</attribute>
      <attribute name="geometry_revision">{geom_rev}</attribute>
    </box>
    <box frame="1" outside="0" occluded="1" xtl="210.0" ytl="220.0" xbr="590.0" ybr="650.0">
      <attribute name="track_id">k1-forklift-1</attribute>
      <attribute name="visibility">occluded</attribute>
      <attribute name="zone_event">none</attribute>
    </box>
    <box frame="2" outside="0" occluded="0" xtl="230.0" ytl="225.0" xbr="610.0" ybr="660.0">
      <attribute name="track_id">k1-forklift-1</attribute>
      <attribute name="visibility">ambiguous</attribute>
      <attribute name="zone_event">object_exited_zone</attribute>
      <attribute name="zone_id">{zone_id}</attribute>
      <attribute name="geometry_revision">{geom_rev}</attribute>
    </box>
    <box frame="{excl_cvat_idx}" outside="0" occluded="1" xtl="300.0" ytl="300.0" xbr="500.0" ybr="500.0">
      <attribute name="track_id">k1-forklift-1</attribute>
      <attribute name="visibility">ambiguous</attribute>
    </box>
  </track>
  <track id="1" label="pallet">
    <box frame="12" outside="0" occluded="0" xtl="400.0" ytl="400.0" xbr="600.0" ybr="600.0">
      <attribute name="track_id">k1-pallet-1</attribute>
      <attribute name="visibility">visible</attribute>
    </box>
  </track>
</annotations>
""",
        encoding="utf-8",
    )

    # Unreviewed draft must fail K.1 gate
    draft_ml6 = map_cvat_export_to_ml6(xml_path, pilot, reviewed=False)
    draft_val = validate_k1_heldout_manifest(
        draft_ml6,
        allowed_labels=load_canonical_labels(),
        splits_manifest=load_split_manifest(),
    )
    assert draft_val["valid"] is False
    assert {"unreviewed_annotations"} == {e["reason"] for e in draft_val["errors"]}

    # Reviewed export must pass K.1 validator with zero errors
    reviewed_ml6 = map_cvat_export_to_ml6(
        xml_path,
        pilot,
        annotation_revision="human-review-ml3-v1@pilot001",
        reviewed=True,
    )
    val_report = validate_k1_heldout_manifest(
        reviewed_ml6,
        allowed_labels=load_canonical_labels(),
        splits_manifest=load_split_manifest(),
    )
    assert val_report["valid"] is True, val_report["errors"]
    assert val_report["error_count"] == 0

    out_seq0 = reviewed_ml6["sequences"][0]
    assert out_seq0["recording_id"] == seq0["recording_id"]
    assert out_seq0["origin_pts_us"] == seq0["origin_pts_us"]
    assert out_seq0["frames"][0]["source_pts_us"] == (
        out_seq0["origin_pts_us"] + out_seq0["frames"][0]["recording_offset_us"]
    )
    assert out_seq0["frames"][0]["annotations"][0]["track_id"] == "k1-forklift-1"
    assert out_seq0["frames"][1]["annotations"][0]["visibility"] == "occluded"
    assert out_seq0["frames"][2]["annotations"][0]["visibility"] == "ambiguous"
    assert out_seq0["frames"][-2]["coverage_state"] == "excluded"
    assert out_seq0["frames"][-2]["annotations"] == []
    assert [e["event_type"] for e in out_seq0["events"]] == [
        "object_entered_zone",
        "object_exited_zone",
    ]
    assert all(e["geometry_revision"] == geom_rev for e in out_seq0["events"])


def test_coco_json_roundtrip_preserves_lineage_and_validates(tmp_path: Path) -> None:
    pilot = prepare_pilot_manifest(DEFAULT_REVIEW_PACKET_PATH, frames_per_sequence=6)
    first_frame = pilot["cvat_frames"][0]
    seq0 = pilot["sequences"][0]
    coco_payload = {
        "images": [
            {
                "id": 1,
                "file_name": first_frame["cvat_image_name"],
                "width": seq0["width"],
                "height": seq0["height"],
            }
        ],
        "categories": [{"id": 1, "name": "forklift"}],
        "annotations": [
            {
                "id": 1,
                "image_id": 1,
                "category_id": 1,
                "bbox": [192.0, 216.0, 384.0, 432.0],
                "attributes": {
                    "track_id": "k1-forklift-coco-1",
                    "visibility": "visible",
                    "zone_event": "object_entered_zone",
                    "zone_id": seq0["zones"][0]["zone_id"],
                    "geometry_revision": seq0["zones"][0]["revision"],
                },
            }
        ],
    }
    coco_path = tmp_path / "coco_export.json"
    coco_path.write_text(json.dumps(coco_payload), encoding="utf-8")

    ml6 = map_cvat_export_to_ml6(
        coco_path,
        pilot,
        annotation_revision="human-review-ml3-v1@coco001",
        reviewed=True,
    )
    report = validate_k1_heldout_manifest(
        ml6,
        allowed_labels=load_canonical_labels(),
        splits_manifest=load_split_manifest(),
    )
    assert report["valid"] is True, report["errors"]
    assert ml6["sequences"][0]["frames"][0]["annotations"][0]["track_id"] == "k1-forklift-coco-1"


def test_prepare_packet_batches_covers_remaining_frames_and_merges(tmp_path: Path) -> None:
    pilot = prepare_pilot_manifest(DEFAULT_REVIEW_PACKET_PATH, frames_per_sequence=12)
    plan = prepare_packet_batches(
        DEFAULT_REVIEW_PACKET_PATH,
        frames_per_sequence_per_batch=12,
        exclude_pilot_frames=True,
        pilot_frames_per_sequence=12,
    )
    assert plan["contract"] == "k1_cvat_batch_plan_v1"
    assert plan["batch_count"] == 12
    assert plan["total_frames"] == 276

    bounded_plan = prepare_packet_batches(
        DEFAULT_REVIEW_PACKET_PATH,
        frames_per_sequence_per_batch=12,
        exclude_pilot_frames=False,
        max_batches=2,
    )
    assert bounded_plan["batch_count"] == 2
    assert bounded_plan["total_frames"] == 48

    empty_xml = tmp_path / "empty.xml"
    empty_xml.write_text('<?xml version="1.0" encoding="utf-8"?><annotations><version>1.1</version></annotations>', encoding="utf-8")

    pilot_ml6 = map_cvat_export_to_ml6(empty_xml, pilot, annotation_revision="human-review-ml3-v1@p", reviewed=True)
    batch_ml6s = [
        map_cvat_export_to_ml6(
            empty_xml,
            b,
            annotation_revision=f"human-review-ml3-v1@b{b['batch_index']:03d}",
            reviewed=True,
        )
        for b in plan["batches"]
    ]
    merged = merge_ml6_batches([pilot_ml6, *batch_ml6s], annotation_revision="human-review-ml3-v1@full")
    assert merged["reviewed"] is True
    assert [len(s["frames"]) for s in merged["sequences"]] == [150, 150]
    for s in merged["sequences"]:
        indices = [f["frame_index"] for f in s["frames"]]
        assert indices == sorted(set(indices))

    val_report = validate_k1_heldout_manifest(
        merged,
        allowed_labels=load_canonical_labels(),
        splits_manifest=load_split_manifest(),
    )
    assert val_report["valid"] is True, val_report["errors"]

    # If any batch is unreviewed, merged manifest must fail K.1 gate
    unreviewed_batch = map_cvat_export_to_ml6(empty_xml, plan["batches"][0], reviewed=False)
    merged_unreviewed = merge_ml6_batches([pilot_ml6, unreviewed_batch], annotation_revision="draft")
    assert merged_unreviewed["reviewed"] is False
    unrev_report = validate_k1_heldout_manifest(
        merged_unreviewed,
        allowed_labels=load_canonical_labels(),
        splits_manifest=load_split_manifest(),
    )
    assert unrev_report["valid"] is False
    assert {"unreviewed_annotations"} == {e["reason"] for e in unrev_report["errors"]}
