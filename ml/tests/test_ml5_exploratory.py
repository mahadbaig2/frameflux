"""Tests for the exploratory ML.5 RF-DETR Nano Colab helpers and notebook."""

from __future__ import annotations

import importlib.util
import json
import warnings
import zipfile
from pathlib import Path

import numpy as np
import pytest

from ml.training.detection.ml5_colab_helpers import (
    CANONICAL_CLASSES,
    EXPLORATORY_SMOKE_CONFIG,
    PINNED_PACKAGES,
    apply_rfdetr_numpy_scalar_patch,
    create_exploratory_upload_archive,
    preflight_exploratory_bundle,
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


def _build_valid_bundle(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    clearance = {
        "schema_version": 1,
        "human_reviewed_pallet_labels": False,
        "cvat_credentials_included": False,
        "train_recording_groups": ["grp_smartspaces_017", "grp_smartspaces_022"],
        "val_recording_groups": ["grp_smartspaces_026_cam0"],
        "forbidden_groups_excluded": ["grp_smartspaces_025", "grp_smartspaces_027"],
        "split_independence_verified": True,
        "unknown_label_policy": "preserve_as_unknown_never_treat_as_verified_negative",
        "agent_reviewed": True,
        "zero_warehouse_027_verified": True,
    }
    (root / "exploratory_clearance.json").write_text(json.dumps(clearance), encoding="utf-8")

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
            {"id": 3, "image_id": 1, "category_id": 11, "bbox": [5, 5, 20, 20]},  # unknown
            {"id": 4, "image_id": 1, "category_id": 12, "bbox": [0, 0, 30, 30]},  # ignore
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
        ],
    )
    return root


def test_exploratory_preflight_and_prepare_excludes_ignore_unknown(tmp_path: Path) -> None:
    bundle = _build_valid_bundle(tmp_path / "bundle")
    report = preflight_exploratory_bundle(bundle)
    assert report["status"] == "ACCEPTED"
    assert report["run_mode"] == "exploratory_smoke"
    assert report["release_eligible"] is False
    assert report["human_reviewed_pallet_labels"] is False
    assert report["train_trainable_annotations"] == 2
    assert report["valid_trainable_annotations"] == 1

    prepared = tmp_path / "prepared"
    prep = prepare_rfdetr_coco_view(bundle, prepared)
    assert prep["excluded_annotations"]["train"] == {"unknown": 1, "ignore": 1}
    assert prep["excluded_annotations"]["valid"] == {}
    assert prep["rfdetr_test_loader"] == {"source": "valid", "evaluation_enabled": False}
    assert (prepared / "test" / "_annotations.coco.json").is_file()
    assert (prepared / "test" / "grp_smartspaces_026_cam0_Camera_0000_f000000.jpg").is_file()

    cleaned_train = json.loads((prepared / "train" / "_annotations.coco.json").read_text(encoding="utf-8"))
    cat_names = [c["name"] for c in cleaned_train["categories"]]
    assert "ignore" not in cat_names
    assert "unknown" not in cat_names
    assert len(cleaned_train["annotations"]) == 2
    assert (prepared / "train" / "grp_smartspaces_017_Camera_0000_f000000.jpg").exists()

    archive_zip = tmp_path / "exploratory_ml5_bundle.zip"
    create_exploratory_upload_archive(bundle, archive_zip)
    with zipfile.ZipFile(archive_zip, "r") as zf:
        names = set(zf.namelist())
    assert "exploratory_clearance.json" in names
    assert "train/_annotations.coco.json" in names
    assert "valid/_annotations.coco.json" in names
    assert "valid/grp_smartspaces_026_cam0_Camera_0000_f000000.jpg" in names


def test_exploratory_prepare_masks_ignored_regions(tmp_path: Path) -> None:
    from PIL import Image

    bundle = _build_valid_bundle(tmp_path / "bundle")
    train_img = bundle / "train" / "grp_smartspaces_017_Camera_0000_f000000.jpg"
    Image.new("RGB", (100, 100), color=(255, 0, 0)).save(train_img)
    val_img = bundle / "valid" / "grp_smartspaces_026_cam0_Camera_0000_f000000.jpg"
    Image.new("RGB", (100, 100), color=(0, 255, 0)).save(val_img)

    prepared = tmp_path / "prepared_masked"
    prep = prepare_rfdetr_coco_view(bundle, prepared, mask_ignored_regions=True)
    assert prep["mask_ignored_regions"] is True
    with Image.open(prepared / "train" / train_img.name) as out_im:
        px = out_im.getpixel((10, 10))
        assert all(abs(c - exp) <= 5 for c, exp in zip(px, (124, 116, 104), strict=True))
    # Raw bundle image remains untouched.
    with Image.open(train_img) as raw_im:
        assert raw_im.getpixel((10, 10)) != (124, 116, 104)


def test_exploratory_preflight_rejects_human_reviewed_true(tmp_path: Path) -> None:
    bundle = _build_valid_bundle(tmp_path / "bundle")
    cpath = bundle / "exploratory_clearance.json"
    c = json.loads(cpath.read_text(encoding="utf-8"))
    c["human_reviewed_pallet_labels"] = True
    cpath.write_text(json.dumps(c), encoding="utf-8")

    with pytest.raises(ValueError, match="human_reviewed_pallet_labels == False"):
        preflight_exploratory_bundle(bundle)


def test_exploratory_preflight_rejects_warehouse_027_leakage(tmp_path: Path) -> None:
    bundle = _build_valid_bundle(tmp_path / "bundle")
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
    )
    with pytest.raises(ValueError, match="LEAKAGE in valid"):
        preflight_exploratory_bundle(bundle)


def test_exploratory_preflight_rejects_missing_valid_image_and_empty_valid_anns(tmp_path: Path) -> None:
    bundle = _build_valid_bundle(tmp_path / "bundle")
    _write_coco_split(
        bundle / "valid",
        images=[
            {
                "id": 1,
                "file_name": "grp_smartspaces_026_cam0_Camera_0000_f000000.jpg",
                "width": 1920,
                "height": 1080,
                "frameflux_meta": {"recording_group": "grp_smartspaces_026_cam0"},
            }
        ],
        annotations=[],
        create_files=False,
    )
    (bundle / "valid" / "grp_smartspaces_026_cam0_Camera_0000_f000000.jpg").unlink(missing_ok=True)
    with pytest.raises(ValueError) as exc_info:
        preflight_exploratory_bundle(bundle)
    msg = str(exc_info.value)
    assert "missing on disk" in msg
    assert "0 usable canonical annotations" in msg


def _load_temp_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_apply_rfdetr_numpy_scalar_patch(tmp_path: Path) -> None:
    fake_path = tmp_path / "fake_rfdetr_engine.py"
    fake_path.write_text(
        "import numpy as np\n"
        "def coco_extended_metrics(iou_thrs):\n"
        "    iou50_idx = int(np.argwhere(np.isclose(iou_thrs, 0.50)))\n"
        "    return iou50_idx\n",
        encoding="utf-8",
    )
    fake_engine = _load_temp_module(fake_path, "fake_rfdetr_engine")
    iou_thrs = np.linspace(0.50, 0.95, 10)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            fake_engine.coco_extended_metrics(iou_thrs)
        except TypeError:
            pass
        else:
            assert any(issubclass(w.category, DeprecationWarning) for w in caught)

    first = apply_rfdetr_numpy_scalar_patch(fake_engine)
    assert first["active"] is True
    assert first["already_compatible"] is False
    with warnings.catch_warnings(record=True) as post_caught:
        warnings.simplefilter("error", DeprecationWarning)
        assert fake_engine.coco_extended_metrics(iou_thrs) == 0
        assert not post_caught

    second = apply_rfdetr_numpy_scalar_patch(fake_engine)
    assert second["active"] is False
    assert second["already_compatible"] is True

    unexpected_path = tmp_path / "unexpected_rfdetr_engine.py"
    unexpected_path.write_text("def coco_extended_metrics(iou_thrs):\n    return 0\n", encoding="utf-8")
    unexpected_engine = _load_temp_module(unexpected_path, "unexpected_rfdetr_engine")
    with pytest.raises(RuntimeError, match=r"Unexpected rfdetr\.engine\.coco_extended_metrics"):
        apply_rfdetr_numpy_scalar_patch(unexpected_engine)


def test_notebooks_separation_and_exploratory_config() -> None:
    assert EXPLORATORY_SMOKE_CONFIG["release_eligible"] is False
    assert EXPLORATORY_SMOKE_CONFIG["human_reviewed_pallet_labels"] is False
    assert EXPLORATORY_SMOKE_CONFIG["registry_target"] is None
    assert "rfdetr[onnxexport]==1.2.1" in PINNED_PACKAGES
    assert "transformers==4.51.3" in PINNED_PACKAGES
    assert "peft==0.15.2" in PINNED_PACKAGES
    assert "onnx==1.18.0" in PINNED_PACKAGES

    repo_root = Path(__file__).resolve().parents[2]
    release_nb_text = (repo_root / "ml" / "notebooks" / "ml5_rfdetr_nano_train.ipynb").read_text(encoding="utf-8")
    assert "human_reviewed_pallet_labels') is True" in release_nb_text

    exp_nb = json.loads((repo_root / "ml" / "notebooks" / "ml5_rfdetr_nano_exploratory.ipynb").read_text(encoding="utf-8"))
    assert exp_nb["nbformat"] == 4
    exp_nb_text = json.dumps(exp_nb)
    assert "preflight_exploratory_bundle" in exp_nb_text
    assert "prepare_rfdetr_coco_view" in exp_nb_text
    assert "apply_rfdetr_numpy_scalar_patch" in exp_nb_text
    assert "torchaudio" in exp_nb_text
    assert "from rfdetr import RFDETRNano" in exp_nb_text
    assert "run_test=False" in exp_nb_text
    assert "exploratory_ml5_bundle.zip" in exp_nb_text
    assert EXPLORATORY_SMOKE_CONFIG["evidence_bundle_name"] == "ml5_exploratory_evidence_bundle.zip"
    assert "evidence_bundle_name" in exp_nb_text
    assert "exploratory_smoke" in exp_nb_text
