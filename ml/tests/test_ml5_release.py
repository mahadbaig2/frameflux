"""Tests for the release ML.5 RF-DETR Nano Colab helpers and notebook."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from ml.training.detection.ml5_colab_helpers import (
    CANONICAL_CLASSES,
    PINNED_PACKAGES,
    RELEASE_CONFIG,
    preflight_release_bundle,
    prepare_rfdetr_coco_view,
)


def _write_coco_split(
    split_dir: Path,
    images: list[dict],
    annotations: list[dict],
    *,
    create_files: bool = True,
) -> None:
    split_dir.mkdir(parents=True, exist_ok=True)
    categories = [
        {"id": idx + 1, "name": name, "supercategory": "warehouse"}
        for idx, name in enumerate([*CANONICAL_CLASSES, "unknown", "ignore"])
    ]
    coco = {
        "images": images,
        "annotations": annotations,
        "categories": categories,
    }
    (split_dir / "_annotations.coco.json").write_text(json.dumps(coco), encoding="utf-8")
    if create_files:
        for img in images:
            (split_dir / img["file_name"]).write_bytes(b"fake-jpeg-bytes")


def _build_valid_release_bundle(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    clearance = {
        "schema_version": 1,
        "human_reviewed_pallet_labels": True,
        "cvat_credentials_included": False,
        "train_recording_groups": ["grp_smartspaces_017", "grp_smartspaces_022"],
        "val_recording_groups": ["grp_smartspaces_026_cam0", "grp_taltech_cam1"],
        "forbidden_groups_excluded": ["grp_smartspaces_025", "grp_smartspaces_027"],
        "split_independence_verified": True,
        "unknown_label_policy": "preserve_as_unknown_never_treat_as_verified_negative",
        "zero_warehouse_027_verified": True,
    }
    (root / "dataset_clearance.json").write_text(json.dumps(clearance), encoding="utf-8")

    _write_coco_split(
        root / "train",
        images=[
            {
                "id": 1,
                "file_name": "grp_smartspaces_017_Camera_0000_f000000.jpg",
                "width": 1920,
                "height": 1080,
                "frameflux_meta": {"recording_group": "grp_smartspaces_017"},
            }
        ],
        annotations=[
            {"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 20, 100, 120]},
            {"id": 2, "image_id": 1, "category_id": 2, "bbox": [50, 60, 40, 40]},
            {"id": 3, "image_id": 1, "category_id": 11, "bbox": [5, 5, 10, 10]},  # unknown
            {"id": 4, "image_id": 1, "category_id": 12, "bbox": [200, 200, 30, 30]},  # ignore
        ],
    )
    _write_coco_split(
        root / "valid",
        images=[
            {
                "id": 1,
                "file_name": "grp_smartspaces_026_cam0_Camera_0000_f000000.jpg",
                "width": 1920,
                "height": 1080,
                "frameflux_meta": {"recording_group": "grp_smartspaces_026_cam0"},
            }
        ],
        annotations=[
            {"id": 1, "image_id": 1, "category_id": 1, "bbox": [15, 25, 80, 90]},
            {"id": 2, "image_id": 1, "category_id": 12, "bbox": [0, 0, 20, 20]},  # ignore
        ],
    )
    return root


def test_release_preflight_accepts_human_reviewed_bundle_and_prepares_view(tmp_path: Path) -> None:
    from PIL import Image

    bundle = _build_valid_release_bundle(tmp_path / "release_bundle")
    Image.new("RGB", (300, 300), color=(255, 0, 0)).save(
        bundle / "train" / "grp_smartspaces_017_Camera_0000_f000000.jpg"
    )
    Image.new("RGB", (300, 300), color=(0, 255, 0)).save(
        bundle / "valid" / "grp_smartspaces_026_cam0_Camera_0000_f000000.jpg"
    )

    report = preflight_release_bundle(bundle)
    assert report["status"] == "ACCEPTED"
    assert report["run_mode"] == "release"
    assert report["release_eligible"] is True
    assert report["human_reviewed_pallet_labels"] is True
    assert report["train_trainable_annotations"] == 2
    assert report["valid_trainable_annotations"] == 1

    prepared = tmp_path / "prepared_release"
    prep = prepare_rfdetr_coco_view(
        bundle,
        prepared,
        mask_ignored_regions=True,
        create_loader_test_split=True,
        run_mode="release",
    )
    assert prep["run_mode"] == "release"
    assert prep["release_eligible"] is True
    assert prep["human_reviewed_pallet_labels"] is True
    assert prep["excluded_annotations"]["train"] == {"unknown": 1, "ignore": 1}
    assert prep["excluded_annotations"]["valid"] == {"ignore": 1}
    assert prep["ignore_positive_overlaps"] == []
    assert prep["rfdetr_test_loader"] == {"source": "valid", "evaluation_enabled": False}
    assert (prepared / "release_prep_manifest.json").is_file()
    assert (prepared / "dataset_clearance.json").is_file()
    assert (prepared / "test" / "_annotations.coco.json").is_file()

    for split_name in ("train", "valid"):
        cleaned = json.loads((prepared / split_name / "_annotations.coco.json").read_text(encoding="utf-8"))
        cat_names = {c["name"] for c in cleaned["categories"]}
        assert "ignore" not in cat_names
        assert "unknown" not in cat_names


def test_release_masking_preserves_overlapping_positive_box_and_warns(tmp_path: Path) -> None:
    from PIL import Image

    bundle = _build_valid_release_bundle(tmp_path / "overlap_bundle")
    train_img = bundle / "train" / "grp_smartspaces_017_Camera_0000_f000000.jpg"
    Image.new("RGB", (300, 300), color=(255, 0, 0)).save(train_img)
    Image.new("RGB", (300, 300), color=(0, 255, 0)).save(
        bundle / "valid" / "grp_smartspaces_026_cam0_Camera_0000_f000000.jpg"
    )

    # Place pallet at [150, 150, 40, 40] and ignore at [140, 140, 80, 80] so only pallet overlaps.
    train_ann_path = bundle / "train" / "_annotations.coco.json"
    train_coco = json.loads(train_ann_path.read_text(encoding="utf-8"))
    for ann in train_coco["annotations"]:
        if ann["id"] == 2:
            ann["bbox"] = [150, 150, 40, 40]
        elif ann["id"] == 4:
            ann["bbox"] = [140, 140, 80, 80]
    train_ann_path.write_text(json.dumps(train_coco), encoding="utf-8")

    prepared = tmp_path / "prepared_overlap"
    with pytest.warns(UserWarning, match="Ignored box overlaps positive 'pallet'"):
        prep = prepare_rfdetr_coco_view(
            bundle,
            prepared,
            mask_ignored_regions=True,
            create_loader_test_split=True,
            run_mode="release",
        )

    assert len(prep["ignore_positive_overlaps"]) == 1
    assert prep["ignore_positive_overlaps"][0]["category"] == "pallet"
    assert prep["ignore_positive_overlaps"][0]["coverage_ratio"] == 1.0

    with Image.open(prepared / "train" / train_img.name) as out_im:
        # Non-overlapping ignore pixel (205, 205) is masked to neutral gray.
        masked_px = out_im.getpixel((205, 205))
        assert all(abs(c - exp) <= 5 for c, exp in zip(masked_px, (124, 116, 104), strict=True))
        # Overlapping positive pallet pixel (165, 165) is preserved, not erased.
        pos_px = out_im.getpixel((165, 165))
        assert pos_px[0] > 200 and pos_px[1] < 40 and pos_px[2] < 40


def test_release_preflight_rejects_unreviewed_false(tmp_path: Path) -> None:
    bundle = _build_valid_release_bundle(tmp_path / "unreviewed")
    cpath = bundle / "dataset_clearance.json"
    c = json.loads(cpath.read_text(encoding="utf-8"))
    c["human_reviewed_pallet_labels"] = False
    cpath.write_text(json.dumps(c), encoding="utf-8")

    with pytest.raises(ValueError, match="human_reviewed_pallet_labels == True"):
        preflight_release_bundle(bundle)


def test_release_preflight_rejects_missing_clearance_and_missing_verifications(tmp_path: Path) -> None:
    bundle = _build_valid_release_bundle(tmp_path / "missing_clearance")
    (bundle / "dataset_clearance.json").unlink()
    with pytest.raises(ValueError, match=r"Missing dataset_clearance\.json"):
        preflight_release_bundle(bundle)

    bundle2 = _build_valid_release_bundle(tmp_path / "missing_flags")
    cpath = bundle2 / "dataset_clearance.json"
    c = json.loads(cpath.read_text(encoding="utf-8"))
    c["zero_warehouse_027_verified"] = False
    c["split_independence_verified"] = False
    cpath.write_text(json.dumps(c), encoding="utf-8")
    with pytest.raises(ValueError) as exc_info:
        preflight_release_bundle(bundle2)
    msg = str(exc_info.value)
    assert "zero_warehouse_027_verified == True" in msg
    assert "split_independence_verified == True" in msg


def test_release_preflight_rejects_warehouse_027_and_missing_files(tmp_path: Path) -> None:
    bundle = _build_valid_release_bundle(tmp_path / "leakage_and_missing")
    _write_coco_split(
        bundle / "valid",
        images=[
            {
                "id": 1,
                "file_name": "grp_smartspaces_027_Camera_0000_f000000.jpg",
                "width": 1920,
                "height": 1080,
                "frameflux_meta": {"recording_group": "grp_smartspaces_027"},
            }
        ],
        annotations=[{"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 10, 50, 50]}],
        create_files=False,
    )
    (bundle / "valid" / "grp_smartspaces_026_cam0_Camera_0000_f000000.jpg").unlink(missing_ok=True)
    with pytest.raises(ValueError) as exc_info:
        preflight_release_bundle(bundle)
    msg = str(exc_info.value)
    assert "LEAKAGE in valid" in msg
    assert "missing on disk" in msg


def test_release_notebook_structure_ast_and_contract() -> None:
    assert RELEASE_CONFIG["run_mode"] == "release"
    assert RELEASE_CONFIG["release_eligible"] is True
    assert RELEASE_CONFIG["human_reviewed_pallet_labels"] is True
    assert RELEASE_CONFIG["registry_target"] == "ml/registry/detector_release.yaml"
    assert RELEASE_CONFIG["onnx_filename"] == "rfdetr_nano_warehouse_v1.onnx"
    assert RELEASE_CONFIG["evidence_bundle_name"] == "ml5_release_evidence_bundle.zip"
    assert "rfdetr[onnxexport]==1.2.1" in PINNED_PACKAGES

    repo_root = Path(__file__).resolve().parents[2]
    nb_path = repo_root / "ml" / "notebooks" / "ml5_rfdetr_nano_train.ipynb"
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4

    code_sources: list[str] = []
    for idx, cell in enumerate(nb["cells"]):
        if cell["cell_type"] == "code":
            src = "".join(cell["source"])
            ast.parse(src, filename=f"ml5_rfdetr_nano_train.ipynb#cell_{idx}")
            code_sources.append(src)

    full_code = "\n".join(code_sources)
    assert "RELEASE_CONFIG" in full_code
    assert "preflight_release_bundle" in full_code
    assert "prepare_rfdetr_coco_view" in full_code
    assert "mask_ignored_regions=True" in full_code
    assert "create_loader_test_split=True" in full_code
    assert 'run_mode="release"' in full_code
    assert "apply_rfdetr_numpy_scalar_patch" in full_code
    assert "torchaudio" in full_code
    assert "from rfdetr import RFDETRNano" in full_code
    assert full_code.count("run_test=False") >= 2
    assert "checksums.json" in full_code
    assert "warehouse_coco_v1.zip" in full_code
    assert "exploratory" not in full_code.lower()
