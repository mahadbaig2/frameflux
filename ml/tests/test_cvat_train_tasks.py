"""Tests for Smart Spaces train manifest verification, pilot selection, and CVAT export conversion."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
import yaml

from scripts.warehouse.prepare_cvat_train_tasks import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_PILOT_PACKET_PATH,
    collect_full_queue_records,
    convert_cvat_export_to_bundle,
    prepare_batched_queue_bundles,
    prepare_queue_bundle,
    select_pilot_frames,
    verify_train_manifest,
)


def test_committed_train_manifest_and_pilot_packet_are_valid() -> None:
    report = verify_train_manifest(
        manifest_path=DEFAULT_MANIFEST_PATH,
        smartspaces_root=Path(".models/warehouse/smartspaces"),
        verify_checksums=False,
    )
    assert report.passed, f"Manifest verification failed: {report.errors}"
    assert report.cameras_verified == 7
    assert report.total_frames == 1400
    assert report.frames_with_forklift == 712
    assert report.train_groups == ["grp_smartspaces_017", "grp_smartspaces_022"]
    assert "grp_smartspaces_026_cam0" in report.val_groups
    assert report.forbidden_groups_present == []
    assert report.human_reviewed is False
    assert report.ready_for_ml5_training is False

    manifest = json.loads(DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8"))
    pilot = select_pilot_frames(manifest, per_camera=4)
    committed_pilot = json.loads(DEFAULT_PILOT_PACKET_PATH.read_text(encoding="utf-8"))
    assert pilot["pilot_frame_count"] == 28
    assert pilot == committed_pilot
    tags = pilot["pilot_tag_counts"]
    for required_tag in (
        "forklift",
        "missing_pallet_box",
        "empty_upstream",
        "occluded",
        "small_object",
        "unknown_region",
    ):
        assert tags.get(required_tag, 0) > 0, f"Pilot missing tag {required_tag}"


def test_verify_rejects_warehouse_027_and_val_leakage(tmp_path: Path) -> None:
    manifest = json.loads(DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest["cameras"][0]["recording_group"] = "grp_smartspaces_027"
    manifest["cameras"][0]["upstream_path"] = "MTMC_Tracking_2026/test/Warehouse_027/videos/Camera_0000.mp4"
    bad_path = tmp_path / "bad_manifest.json"
    bad_path.write_text(json.dumps(manifest), encoding="utf-8")

    report = verify_train_manifest(
        manifest_path=bad_path,
        smartspaces_root=tmp_path,
        verify_checksums=False,
    )
    assert not report.passed
    assert any("Warehouse_027" in err or "grp_smartspaces_027" in err for err in report.errors)


def test_prepare_queue_bundle_and_convert_coco_and_xml_roundtrip(tmp_path: Path) -> None:
    pilot = json.loads(DEFAULT_PILOT_PACKET_PATH.read_text(encoding="utf-8"))
    export_dir = tmp_path / "pilot_queue"
    spec = prepare_queue_bundle(
        frame_records=pilot["frames"],
        smartspaces_root=tmp_path,
        export_dir=export_dir,
        extract_images=False,
    )
    assert spec["image_count"] == 28
    assert spec["draft_box_count"] == 96

    # Create dummy images for train and val to test image/annotation pairing
    train_imgs = export_dir / "images"
    train_imgs.mkdir(parents=True, exist_ok=True)
    coco = json.loads((export_dir / "draft_annotations.coco.json").read_text(encoding="utf-8"))
    for img in coco["images"]:
        (train_imgs / img["file_name"]).write_bytes(b"jpg")

    # Simulate human-reviewed CVAT COCO export adding pallet and box annotations
    pallet_cat_id = next(c["id"] for c in coco["categories"] if c["name"] == "pallet")
    box_cat_id = next(c["id"] for c in coco["categories"] if c["name"] == "box")
    next_id = max(a["id"] for a in coco["annotations"]) + 1
    coco["annotations"].append(
        {
            "id": next_id,
            "image_id": coco["images"][0]["id"],
            "category_id": pallet_cat_id,
            "bbox": [100.0, 100.0, 80.0, 60.0],
            "area": 4800.0,
            "iscrowd": 0,
        }
    )
    coco["annotations"].append(
        {
            "id": next_id + 1,
            "image_id": coco["images"][0]["id"],
            "category_id": box_cat_id,
            "bbox": [200.0, 120.0, 40.0, 40.0],
            "area": 1600.0,
            "iscrowd": 0,
        }
    )
    train_zip = tmp_path / "train_export.zip"
    with zipfile.ZipFile(train_zip, "w") as zf:
        zf.writestr("annotations/instances_default.json", json.dumps(coco))
        for img in coco["images"]:
            zf.writestr(f"images/default/{img['file_name']}", b"jpg")

    # Build a val CVAT XML 1.1 export for Warehouse_026
    val_imgs = tmp_path / "val_imgs"
    val_imgs.mkdir()
    (val_imgs / "val_026_f000000.jpg").write_bytes(b"jpg")
    val_xml = tmp_path / "val_annotations.xml"
    val_xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<annotations><version>1.1</version>"
        '<image id="0" name="val_026_f000000.jpg" width="1920" height="1080">'
        '<box label="pallet" xtl="10.0" ytl="20.0" xbr="110.0" ybr="120.0"/>'
        '<box label="forklift" xtl="300.0" ytl="200.0" xbr="500.0" ybr="450.0"/>'
        "</image></annotations>",
        encoding="utf-8",
    )

    out_bundle = tmp_path / "ml5_bundle"
    clearance = convert_cvat_export_to_bundle(
        train_export=train_zip,
        val_export=val_xml,
        output_dir=out_bundle,
        train_images_dir=None,
        val_images_dir=val_imgs,
        human_reviewed_pallet_labels=True,
    )

    assert clearance["human_reviewed_pallet_labels"] is True
    assert clearance["cvat_credentials_included"] is False
    assert clearance["split_independence_verified"] is True
    assert "grp_smartspaces_027" in clearance["forbidden_groups_excluded"]
    assert clearance["train_class_counts"]["pallet"] == 1
    assert clearance["train_class_counts"]["box"] == 1
    assert clearance["train_class_counts"]["unknown"] == 6
    assert clearance["valid_class_counts"]["pallet"] == 1
    assert (out_bundle / "train/_annotations.coco.json").is_file()
    assert (out_bundle / "valid/_annotations.coco.json").is_file()
    assert (out_bundle / "dataset_clearance.json").is_file()
    yolo_cfg = yaml.safe_load((out_bundle / "yolo/data.yaml").read_text(encoding="utf-8"))
    assert "forklift" in yolo_cfg["names"].values()
    assert "pallet" in yolo_cfg["names"].values()


def test_convert_export_rejects_warehouse_027_and_bad_bbox(tmp_path: Path) -> None:
    train_json = tmp_path / "bad_train.json"
    train_json.write_text(
        json.dumps(
            {
                "categories": [{"id": 1, "name": "forklift"}, {"id": 2, "name": "pallet"}],
                "images": [
                    {
                        "id": 1,
                        "file_name": "Warehouse_027_f000000.jpg",
                        "width": 1920,
                        "height": 1080,
                        "frameflux_meta": {"recording_group": "grp_smartspaces_027"},
                    }
                ],
                "annotations": [
                    {"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 10, 5000, 50], "area": 10}
                ],
            }
        ),
        encoding="utf-8",
    )
    val_json = tmp_path / "val.json"
    val_json.write_text(
        json.dumps(
            {
                "categories": [{"id": 1, "name": "forklift"}, {"id": 2, "name": "pallet"}],
                "images": [{"id": 1, "file_name": "val_026.jpg", "width": 1920, "height": 1080}],
                "annotations": [],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r"Warehouse_027|grp_smartspaces_027"):
        convert_cvat_export_to_bundle(
            train_export=train_json,
            val_export=val_json,
            output_dir=tmp_path / "out",
        )


def test_collect_and_prepare_batched_full_queue_excluding_pilot(tmp_path: Path) -> None:
    manifest = json.loads(DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8"))
    pilot = json.loads(DEFAULT_PILOT_PACKET_PATH.read_text(encoding="utf-8"))
    pilot_ids = {fr["sample_id"] for fr in pilot["frames"]}

    remaining = collect_full_queue_records(manifest, exclude_sample_ids=pilot_ids)
    assert len(remaining) == 1400 - 28 == 1372
    assert all(rec["sample_id"] not in pilot_ids for rec in remaining)

    summary = prepare_batched_queue_bundles(
        frame_records=remaining,
        smartspaces_root=tmp_path,
        export_dir=tmp_path / "batches",
        batch_size=200,
        max_batches=2,
        extract_images=False,
    )
    assert summary["total_records"] == 1372
    assert summary["total_batches"] == 7
    assert summary["prepared_batch_count"] == 2
    assert summary["prepared_batches"][0]["image_count"] == 200
    assert summary["prepared_batches"][0]["task_name"] == "frameflux_smartspaces_train_batch_001_v1"
    assert (tmp_path / "batches/batches_manifest.json").is_file()
    assert (tmp_path / "batches/batch_001/cvat_task_spec.json").is_file()
    assert (tmp_path / "batches/batch_002/draft_annotations.coco.json").is_file()

    with pytest.raises(ValueError, match="batch_size"):
        prepare_batched_queue_bundles(
            frame_records=remaining,
            smartspaces_root=tmp_path,
            export_dir=tmp_path / "bad_batches",
            batch_size=501,
            extract_images=False,
        )

    with pytest.raises(ValueError, match="batch_index"):
        prepare_batched_queue_bundles(
            frame_records=remaining,
            smartspaces_root=tmp_path,
            export_dir=tmp_path / "bad_idx",
            batch_size=200,
            batch_index=99,
            extract_images=False,
        )
