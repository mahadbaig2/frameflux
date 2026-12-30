"""Shared RF-DETR Nano config and Colab preflight helpers.

This module keeps the release-grade ML.5 workflow (which requires
``human_reviewed_pallet_labels is True``) strictly separate from the
exploratory pipeline-smoke workflow (which requires
``human_reviewed_pallet_labels is False`` and ``exploratory_clearance.json``).
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import math
import os
import shutil
import sys
import warnings
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PINNED_PACKAGES: tuple[str, ...] = (
    "rfdetr[onnxexport]==1.2.1",
    "transformers==4.51.3",
    "peft==0.15.2",
    "torch==2.6.0",
    "torchvision==0.21.0",
    "onnx==1.18.0",
    "onnxruntime==1.21.0",
    "supervision==0.25.1",
)

CANONICAL_CLASSES: tuple[str, ...] = (
    "forklift",
    "pallet",
    "pallet_truck",
    "box",
    "container",
    "stillage",
    "person",
    "truck",
    "van",
    "trolley",
)

EXCLUDED_EVAL_CATEGORIES: frozenset[str] = frozenset({"ignore", "unknown"})

ALLOWED_TRAIN_GROUPS: frozenset[str] = frozenset(
    {"grp_smartspaces_022", "grp_smartspaces_017"}
)
ALLOWED_VAL_GROUPS: frozenset[str] = frozenset(
    {"grp_smartspaces_026_cam0", "grp_taltech_cam1"}
)
FORBIDDEN_GROUPS: frozenset[str] = frozenset(
    {"grp_smartspaces_027", "grp_smartspaces_025"}
)
FORBIDDEN_SUBSTRINGS: tuple[str, ...] = (
    "warehouse_027",
    "grp_smartspaces_027",
    "warehouse_025",
    "grp_smartspaces_025",
)

EXPECTED_UNKNOWN_POLICY = "preserve_as_unknown_never_treat_as_verified_negative"

RELEASE_BASE_CONFIG: dict[str, Any] = {
    "model": "RFDETRNano",
    "weights_license": "Apache-2.0",
    "seed": 42,
    "resolution": 384,
    "epochs": 30,
    "batch_size": 8,
    "grad_accum_steps": 2,
    "lr": 1e-4,
    "lr_encoder": 1.5e-4,
    "weight_decay": 1e-4,
    "use_ema": True,
    "checkpoint_interval": 1,
    "canonical_classes": list(CANONICAL_CLASSES),
    "allowed_train_groups": sorted(ALLOWED_TRAIN_GROUPS),
    "allowed_val_groups": sorted(ALLOWED_VAL_GROUPS),
    "forbidden_groups": ["grp_smartspaces_027"],
}

EXPLORATORY_SMOKE_CONFIG: dict[str, Any] = {
    **RELEASE_BASE_CONFIG,
    "run_mode": "exploratory_smoke",
    "release_eligible": False,
    "human_reviewed_pallet_labels": False,
    "registry_target": None,
    # Small first-run configuration for Colab T4/L4 pipeline verification.
    "epochs": 3,
    "batch_size": 4,
    "grad_accum_steps": 2,
    "output_drive_dir": "/content/drive/MyDrive/frameflux-ml5-exploratory/runs/rfdetr_nano_exploratory_smoke_v1",
    "onnx_filename": "rfdetr_nano_warehouse_exploratory.onnx",
    "evidence_bundle_name": "ml5_exploratory_evidence_bundle.zip",
}

RELEASE_CONFIG: dict[str, Any] = {
    **RELEASE_BASE_CONFIG,
    "run_mode": "release",
    "release_eligible": True,
    "human_reviewed_pallet_labels": True,
    "registry_target": "ml/registry/detector_release.yaml",
    "output_drive_dir": "/content/drive/MyDrive/frameflux-ml5/runs/rfdetr_nano_v1",
    "onnx_filename": "rfdetr_nano_warehouse_v1.onnx",
    "evidence_bundle_name": "ml5_release_evidence_bundle.zip",
}

IMAGE_EXTENSIONS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png"})


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest for a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_coco_split(
    split_dir: Path,
    split_name: str,
    errors: list[str],
) -> dict[str, Any]:
    """Validate a single COCO split directory and return summary stats."""
    ann_path = split_dir / "_annotations.coco.json"
    if not ann_path.exists():
        errors.append(f"Missing COCO annotations file: {ann_path}")
        return {"images": 0, "annotations": 0, "missing_files": 0, "class_counts": {}}

    try:
        coco = json.loads(ann_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"Failed to parse {ann_path}: {exc}")
        return {"images": 0, "annotations": 0, "missing_files": 0, "class_counts": {}}

    images = coco.get("images")
    annotations = coco.get("annotations")
    categories = coco.get("categories")
    if not isinstance(images, list) or not isinstance(annotations, list) or not isinstance(categories, list):
        errors.append(f"{ann_path} must contain list fields: images, annotations, categories")
        return {"images": 0, "annotations": 0, "missing_files": 0, "class_counts": {}}

    if not images:
        errors.append(f"{split_name} has 0 images in {ann_path}")

    cat_by_id: dict[int, str] = {}
    for cat in categories:
        cid = cat.get("id")
        cname = cat.get("name")
        if not isinstance(cid, int) or not isinstance(cname, str) or not cname:
            errors.append(f"{split_name} contains invalid category entry: {cat}")
            continue
        if cid in cat_by_id:
            errors.append(f"{split_name} has duplicate category_id={cid}")
        cat_by_id[cid] = cname

    seen_img_ids: set[int] = set()
    seen_filenames: set[str] = set()
    missing_files: list[str] = []
    leaked_items: list[str] = []

    for img in images:
        img_id = img.get("id")
        fname = img.get("file_name")
        width = img.get("width")
        height = img.get("height")
        if not isinstance(img_id, int) or not isinstance(fname, str) or not fname:
            errors.append(f"{split_name} has invalid image record: {img}")
            continue
        if img_id in seen_img_ids:
            errors.append(f"{split_name} has duplicate image id={img_id}")
        seen_img_ids.add(img_id)
        if fname in seen_filenames:
            errors.append(f"{split_name} has duplicate file_name={fname}")
        seen_filenames.add(fname)

        if not isinstance(width, (int, float)) or width <= 0 or not isinstance(height, (int, float)) or height <= 0:
            errors.append(f"{split_name} image {fname} has invalid dimensions: {width}x{height}")

        rel_path = Path(fname)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            errors.append(f"{split_name} image path traversal rejected: {fname}")
            continue

        disk_path = split_dir / rel_path
        if not disk_path.exists():
            missing_files.append(fname)

        meta_group = str((img.get("frameflux_meta") or {}).get("recording_group", "")).lower()
        lower_fname = fname.lower()
        for bad in FORBIDDEN_SUBSTRINGS:
            if bad in lower_fname or bad in meta_group:
                leaked_items.append(f"{fname} (group={meta_group or 'unknown'})")

    if missing_files:
        errors.append(
            f"{split_name}: {len(missing_files)} image file(s) referenced in _annotations.coco.json "
            f"are missing on disk (first: {missing_files[0]})"
        )
    if leaked_items:
        errors.append(
            f"LEAKAGE in {split_name}: forbidden group/camera found in COCO images: {leaked_items[:5]}"
        )

    seen_ann_ids: set[int] = set()
    class_counts: dict[str, int] = {}
    for ann in annotations:
        ann_id = ann.get("id")
        img_id = ann.get("image_id")
        cat_id = ann.get("category_id")
        bbox = ann.get("bbox")
        if not isinstance(ann_id, int) or ann_id in seen_ann_ids:
            errors.append(f"{split_name} has invalid/duplicate annotation id={ann_id}")
            continue
        seen_ann_ids.add(ann_id)
        if img_id not in seen_img_ids:
            errors.append(f"{split_name} annotation {ann_id} references unknown image_id={img_id}")
        if cat_id not in cat_by_id:
            errors.append(f"{split_name} annotation {ann_id} references unknown category_id={cat_id}")
            continue
        if (
            not isinstance(bbox, list)
            or len(bbox) != 4
            or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in bbox)
            or bbox[2] <= 0
            or bbox[3] <= 0
        ):
            errors.append(f"{split_name} annotation {ann_id} has invalid bbox={bbox}")
        cname = cat_by_id[cat_id]
        class_counts[cname] = class_counts.get(cname, 0) + 1

    trainable_count = sum(
        cnt for cname, cnt in class_counts.items() if cname not in EXCLUDED_EVAL_CATEGORIES
    )
    if trainable_count == 0:
        errors.append(
            f"{split_name} has 0 usable canonical annotations (class_counts={class_counts}); "
            "cannot run training/validation evaluation without at least 1 canonical annotation"
        )

    return {
        "images": len(images),
        "annotations": len(annotations),
        "trainable_annotations": trainable_count,
        "missing_files": len(missing_files),
        "filenames": seen_filenames,
        "categories": list(cat_by_id.values()),
        "class_counts": class_counts,
        "coco": coco,
    }


def _preflight_bundle(dataset_dir: str | Path, *, run_mode: str) -> dict[str, Any]:
    """Run strict preflight checks on an ML.5 COCO bundle for the given run_mode."""
    if run_mode not in {"exploratory_smoke", "release"}:
        raise ValueError(f"Unsupported run_mode={run_mode!r}; expected 'exploratory_smoke' or 'release'")

    is_release = run_mode == "release"
    clearance_filename = "dataset_clearance.json" if is_release else "exploratory_clearance.json"
    expected_human_reviewed = is_release
    error_prefix = "RELEASE PREFLIGHT FAILED" if is_release else "EXPLORATORY PREFLIGHT FAILED"

    root = Path(dataset_dir)
    errors: list[str] = []

    if not root.exists() or not root.is_dir():
        raise ValueError(f"Dataset bundle directory not found: {root}")

    clearance_path = root / clearance_filename
    if not clearance_path.exists():
        raise ValueError(
            f"Missing {clearance_filename} in {root}; "
            f"{run_mode} notebook requires explicit clearance metadata"
        )

    try:
        clearance = json.loads(clearance_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Failed to parse {clearance_path}: {exc}") from exc

    if clearance.get("human_reviewed_pallet_labels") is not expected_human_reviewed:
        if is_release:
            errors.append(
                "dataset_clearance.json must record human_reviewed_pallet_labels == True "
                f"(got {clearance.get('human_reviewed_pallet_labels')!r}); "
                "use ml5_rfdetr_nano_exploratory.ipynb for unreviewed smoke runs"
            )
        else:
            errors.append(
                "exploratory_clearance.json must explicitly preserve "
                "human_reviewed_pallet_labels == False (got "
                f"{clearance.get('human_reviewed_pallet_labels')!r}); use the release notebook for human-reviewed runs"
            )
    if clearance.get("cvat_credentials_included", True) is not False:
        errors.append("CVAT credentials must NOT be included (cvat_credentials_included must be False)")
    if not is_release and clearance.get("agent_reviewed") is not True:
        errors.append("exploratory_clearance.json must record agent_reviewed == True")
    if clearance.get("zero_warehouse_027_verified") is not True:
        errors.append(f"{clearance_filename} must record zero_warehouse_027_verified == True")
    if clearance.get("split_independence_verified") is not True:
        errors.append(f"{clearance_filename} must record split_independence_verified == True")
    if clearance.get("unknown_label_policy") != EXPECTED_UNKNOWN_POLICY:
        errors.append(
            f"unknown_label_policy must be {EXPECTED_UNKNOWN_POLICY!r}, "
            f"got {clearance.get('unknown_label_policy')!r}"
        )

    train_groups = set(clearance.get("train_recording_groups") or [])
    val_groups = set(clearance.get("val_recording_groups") or [])
    if not train_groups:
        errors.append("train_recording_groups must be non-empty")
    if not val_groups:
        errors.append("val_recording_groups must be non-empty")
    if not train_groups.isdisjoint(val_groups):
        errors.append(f"Group overlap between train and val: {sorted(train_groups & val_groups)}")

    all_groups = train_groups | val_groups
    forbidden_found = all_groups & FORBIDDEN_GROUPS
    if forbidden_found:
        errors.append(f"LEAKAGE: forbidden group(s) in train/val: {sorted(forbidden_found)}")

    disallowed_train = train_groups - ALLOWED_TRAIN_GROUPS
    if disallowed_train:
        errors.append(f"Unapproved train recording group(s) for public Colab: {sorted(disallowed_train)}")
    disallowed_val = val_groups - ALLOWED_VAL_GROUPS
    if disallowed_val:
        errors.append(f"Unapproved val recording group(s) for public Colab: {sorted(disallowed_val)}")

    train_stats = _validate_coco_split(root / "train", "train", errors)
    val_stats = _validate_coco_split(root / "valid", "valid", errors)

    overlap_files = train_stats.get("filenames", set()) & val_stats.get("filenames", set())
    if overlap_files:
        errors.append(f"Filename overlap between train and valid: {sorted(overlap_files)[:5]}")

    train_counts = train_stats.get("class_counts", {})
    if train_counts.get("forklift", 0) <= 0 or train_counts.get("pallet", 0) <= 0:
        errors.append(
            f"train split must contain >0 forklift and pallet annotations (got {train_counts})"
        )

    if errors:
        bullet_list = "\n - ".join(errors)
        raise ValueError(f"{error_prefix} ({len(errors)} issue(s)):\n - {bullet_list}")

    return {
        "status": "ACCEPTED",
        "run_mode": run_mode,
        "release_eligible": is_release,
        "human_reviewed_pallet_labels": expected_human_reviewed,
        "dataset_dir": str(root),
        "train_recording_groups": sorted(train_groups),
        "val_recording_groups": sorted(val_groups),
        "train_images": train_stats["images"],
        "train_annotations": train_stats["annotations"],
        "train_trainable_annotations": train_stats["trainable_annotations"],
        "train_class_counts": train_counts,
        "valid_images": val_stats["images"],
        "valid_annotations": val_stats["annotations"],
        "valid_trainable_annotations": val_stats["trainable_annotations"],
        "valid_class_counts": val_stats["class_counts"],
    }


def preflight_exploratory_bundle(dataset_dir: str | Path) -> dict[str, Any]:
    """Run strict preflight checks on an exploratory ML.5 COCO bundle.

    Raises ``ValueError`` if any governance, leakage, layout, or data integrity
    check fails. Returns a machine-readable preflight summary dict on success.
    """
    return _preflight_bundle(dataset_dir, run_mode="exploratory_smoke")


def preflight_release_bundle(dataset_dir: str | Path) -> dict[str, Any]:
    """Run strict preflight checks on a human-reviewed release ML.5 COCO bundle.

    Requires ``dataset_clearance.json`` with ``human_reviewed_pallet_labels == True``,
    ``split_independence_verified == True``, ``zero_warehouse_027_verified == True``,
    ``cvat_credentials_included == False``, and valid non-leaking COCO splits.
    """
    return _preflight_bundle(dataset_dir, run_mode="release")


def _link_or_copy(src: Path, dst: Path) -> None:
    """Create a symlink/hardlink when possible, otherwise copy the file."""
    if dst.exists():
        return
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _bbox_intersection_area(box_a: list[float], box_b: list[float]) -> float:
    """Return intersection area between two COCO [x, y, w, h] bounding boxes."""
    ax1, ay1, aw, ah = box_a
    bx1, by1, bw, bh = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax1 + aw, bx1 + bw)
    iy2 = min(ay1 + ah, by1 + bh)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    return (ix2 - ix1) * (iy2 - iy1)


def prepare_rfdetr_coco_view(
    dataset_dir: str | Path,
    prepared_dir: str | Path,
    *,
    mask_ignored_regions: bool = False,
    create_loader_test_split: bool = True,
    run_mode: str = "exploratory_smoke",
) -> dict[str, Any]:
    """Build a clean RF-DETR COCO view excluding ``ignore`` and ``unknown`` labels.

    Follows ``ml/configs/taxonomy.yaml``: ``ignore`` and ``unknown`` boxes are
    excluded from positive/negative loss and eval rather than turned into
    trainable classes, while preserving the raw bundle untouched. Because
    ``rfdetr==1.2.1`` has no spatial ignore-region loss mask, setting
    ``mask_ignored_regions=True`` fills ``ignore``/``unknown`` bboxes in
    ``train`` images with neutral ImageNet mean gray ``(124, 116, 104)`` while
    restoring any overlapping retained positive box pixels so positive
    instances are never erased.

    When ``create_loader_test_split=True``, copies ``valid/`` to ``test/``
    because ``rfdetr==1.2.1`` constructs the ``test`` dataloader even when
    ``run_test=False``. ``Warehouse_027`` is never included.
    """
    report = _preflight_bundle(dataset_dir, run_mode=run_mode)
    is_release = run_mode == "release"
    clearance_filename = "dataset_clearance.json" if is_release else "exploratory_clearance.json"
    prep_manifest_filename = "release_prep_manifest.json" if is_release else "exploratory_prep_manifest.json"
    src_root = Path(dataset_dir)
    dst_root = Path(prepared_dir)
    if dst_root.exists():
        shutil.rmtree(dst_root)
    dst_root.mkdir(parents=True, exist_ok=True)

    canonical_cats = [
        {"id": idx + 1, "name": name, "supercategory": "warehouse"}
        for idx, name in enumerate(CANONICAL_CLASSES)
    ]
    name_to_canonical_id = {c["name"]: c["id"] for c in canonical_cats}

    excluded_summary: dict[str, dict[str, int]] = {}
    ignore_positive_overlaps: list[dict[str, Any]] = []
    for split_name in ("train", "valid"):
        src_split = src_root / split_name
        dst_split = dst_root / split_name
        dst_split.mkdir(parents=True, exist_ok=True)

        coco = json.loads((src_split / "_annotations.coco.json").read_text(encoding="utf-8"))
        src_cat_names = {c["id"]: c["name"] for c in coco["categories"]}

        for img in coco["images"]:
            _link_or_copy(src_split / img["file_name"], dst_split / img["file_name"])

        kept_anns: list[dict[str, Any]] = []
        excluded_counts: dict[str, int] = {}
        ignored_boxes_by_img: dict[int, list[list[float]]] = {}
        kept_anns_by_img: dict[int, list[tuple[dict[str, Any], str]]] = {}
        for ann in coco["annotations"]:
            cname = src_cat_names[ann["category_id"]]
            if cname in EXCLUDED_EVAL_CATEGORIES:
                excluded_counts[cname] = excluded_counts.get(cname, 0) + 1
                ignored_boxes_by_img.setdefault(ann["image_id"], []).append(ann["bbox"])
                continue
            if cname not in name_to_canonical_id:
                excluded_counts[cname] = excluded_counts.get(cname, 0) + 1
                continue
            new_ann = dict(ann)
            new_ann["category_id"] = name_to_canonical_id[cname]
            kept_anns.append(new_ann)
            kept_anns_by_img.setdefault(ann["image_id"], []).append((new_ann, cname))

        if mask_ignored_regions and split_name == "train" and ignored_boxes_by_img:
            from PIL import Image, ImageDraw

            img_by_id = {img["id"]: img["file_name"] for img in coco["images"]}
            for img_id, boxes in ignored_boxes_by_img.items():
                fname = img_by_id[img_id]
                pos_entries = kept_anns_by_img.get(img_id, [])
                for pos_ann, pos_cname in pos_entries:
                    pos_box = pos_ann["bbox"]
                    pos_area = pos_box[2] * pos_box[3]
                    if pos_area <= 0:
                        continue
                    for ign_box in boxes:
                        inter_area = _bbox_intersection_area(ign_box, pos_box)
                        if inter_area > 0:
                            coverage = inter_area / pos_area
                            ignore_positive_overlaps.append(
                                {
                                    "image_id": img_id,
                                    "file_name": fname,
                                    "annotation_id": pos_ann["id"],
                                    "category": pos_cname,
                                    "coverage_ratio": round(coverage, 4),
                                }
                            )
                            warnings.warn(
                                f"Ignored box overlaps positive {pos_cname!r} annotation "
                                f"id={pos_ann['id']} in {fname} (coverage={coverage:.2%}); "
                                "preserving positive box pixels during masking.",
                                UserWarning,
                                stacklevel=2,
                            )

                dst_img = dst_split / fname
                # Replace hardlink/copy with a masked copy so raw bundle is untouched.
                if dst_img.exists():
                    dst_img.unlink()
                with Image.open(src_split / fname) as im:
                    rgb_orig = im.convert("RGB")
                    rgb = rgb_orig.copy()
                    draw = ImageDraw.Draw(rgb)
                    for x, y, w, h in boxes:
                        draw.rectangle([x, y, x + w, y + h], fill=(124, 116, 104))
                    # Restore original pixels inside retained positive boxes so masking never erases them.
                    img_w, img_h = rgb_orig.size
                    for pos_ann, _ in pos_entries:
                        px, py, pw, ph = pos_ann["bbox"]
                        x0 = max(0, math.floor(px))
                        y0 = max(0, math.floor(py))
                        x1 = min(img_w, math.ceil(px + pw))
                        y1 = min(img_h, math.ceil(py + ph))
                        if x1 > x0 and y1 > y0:
                            rgb.paste(rgb_orig.crop((x0, y0, x1, y1)), (x0, y0))
                    rgb.save(dst_img)

        cleaned_coco = {
            "info": {
                **(coco.get("info") or {}),
                "frameflux_run_mode": run_mode,
                "human_reviewed_pallet_labels": is_release,
                "excluded_non_trainable_annotations": excluded_counts,
            },
            "licenses": coco.get("licenses") or [],
            "categories": canonical_cats,
            "images": coco["images"],
            "annotations": kept_anns,
        }
        (dst_split / "_annotations.coco.json").write_text(
            json.dumps(cleaned_coco, indent=2), encoding="utf-8"
        )
        excluded_summary[split_name] = excluded_counts

    shutil.copy2(
        src_root / clearance_filename,
        dst_root / clearance_filename,
    )
    rfdetr_test_loader: dict[str, Any] | None = None
    if create_loader_test_split:
        loader_placeholder = dst_root / "test"
        shutil.copytree(dst_root / "valid", loader_placeholder, dirs_exist_ok=True)
        if not (loader_placeholder / "_annotations.coco.json").is_file():
            raise RuntimeError(f"Failed to create RF-DETR loader placeholder at {loader_placeholder}")
        rfdetr_test_loader = {"source": "valid", "evaluation_enabled": False}

    prep_manifest = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "run_mode": run_mode,
        "release_eligible": is_release,
        "human_reviewed_pallet_labels": is_release,
        "policy": "excluded_ignore_and_unknown_from_loss_and_eval_never_treated_as_verified_negative",
        "rfdetr_ignore_limitation": (
            "rfdetr==1.2.1 ConvertCoco drops iscrowd=1 and has no spatial ignore-region loss mask; "
            "ignore/unknown categories are removed from COCO JSON and train bboxes are pixel-masked "
            "when mask_ignored_regions=True (while preserving overlapping positive box pixels)."
        ),
        "mask_ignored_regions": mask_ignored_regions,
        "ignore_positive_overlaps": ignore_positive_overlaps,
        "canonical_classes": list(CANONICAL_CLASSES),
        "excluded_annotations": excluded_summary,
        "preflight": report,
        "rfdetr_test_loader": rfdetr_test_loader,
    }
    (dst_root / prep_manifest_filename).write_text(
        json.dumps(prep_manifest, indent=2), encoding="utf-8"
    )
    return prep_manifest


def apply_rfdetr_numpy_scalar_patch(engine_module: Any | None = None) -> dict[str, Any]:
    """Patch ``rfdetr.engine.coco_extended_metrics`` for NumPy 2.x scalar conversion.

    ``rfdetr==1.2.1`` calls ``int(np.argwhere(np.isclose(iou_thrs, 0.50)))`` which
    raises ``TypeError: only 0-dimensional arrays can be converted to Python scalars``
    under NumPy 2.x. This helper scopes the replacement to that exact upstream
    expression and reports whether the patch is active.
    """
    if engine_module is None:
        import rfdetr.engine as engine_module  # type: ignore[import-not-found]

    target_fn = engine_module.coco_extended_metrics
    if getattr(target_fn, "_frameflux_numpy_scalar_patched", False):
        return {
            "active": False,
            "already_compatible": True,
            "detail": "rfdetr.engine.coco_extended_metrics already patched by FrameFlux",
        }

    old = "int(np.argwhere(np.isclose(iou_thrs, 0.50)))"
    new = "np.argwhere(np.isclose(iou_thrs, 0.50)).item()"
    source = inspect.getsource(target_fn)

    if new in source:
        return {
            "active": False,
            "already_compatible": True,
            "detail": "rfdetr.engine.coco_extended_metrics already uses .item()",
        }
    if source.count(old) != 1:
        raise RuntimeError(
            "Unexpected rfdetr.engine.coco_extended_metrics implementation; "
            "cannot safely apply NumPy 2.x scalar patch."
        )

    patched_source = source.replace(old, new)
    exec(compile(patched_source, "<rfdetr-metrics-fix>", "exec"), vars(engine_module))
    engine_module.coco_extended_metrics._frameflux_numpy_scalar_patched = True
    return {
        "active": True,
        "already_compatible": False,
        "detail": "Patched rfdetr.engine.coco_extended_metrics for NumPy 2.x scalar conversion (.item())",
    }


def create_exploratory_upload_archive(
    bundle_dir: str | Path,
    archive_path: str | Path,
) -> Path:
    """Validate and package a clean upload zip containing train/, valid/, and clearance JSON."""
    preflight_exploratory_bundle(bundle_dir)
    src = Path(bundle_dir)
    out = Path(archive_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for meta_name in ("exploratory_clearance.json", "dataset_clearance.json"):
            meta_file = src / meta_name
            if meta_file.exists():
                zf.write(meta_file, arcname=meta_name)
        for split_name in ("train", "valid"):
            split_dir = src / split_name
            for item in sorted(split_dir.iterdir()):
                if item.is_file() and (
                    item.name == "_annotations.coco.json"
                    or item.suffix.lower() in IMAGE_EXTENSIONS
                ):
                    zf.write(item, arcname=f"{split_name}/{item.name}")
    return out


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Preflight and optionally prepare/archive an ML.5 COCO bundle."
    )
    parser.add_argument("--bundle-dir", required=True, help="Path to COCO bundle directory")
    parser.add_argument(
        "--mode",
        choices=("exploratory_smoke", "release"),
        default="exploratory_smoke",
        help="Preflight mode: exploratory_smoke or release (default: exploratory_smoke)",
    )
    parser.add_argument("--prepare-dir", help="Optional output path for cleaned RF-DETR COCO view")
    parser.add_argument("--archive-zip", help="Optional output zip path for Colab upload (exploratory_smoke only)")
    args = parser.parse_args(argv)

    try:
        report = _preflight_bundle(args.bundle_dir, run_mode=args.mode)
        print(
            f"PREFLIGHT ACCEPTED ({args.mode}): "
            f"train={report['train_images']} imgs/{report['train_trainable_annotations']} anns, "
            f"valid={report['valid_images']} imgs/{report['valid_trainable_annotations']} anns, "
            f"human_reviewed_pallet_labels={report['human_reviewed_pallet_labels']}"
        )
        if args.prepare_dir:
            prep = prepare_rfdetr_coco_view(
                args.bundle_dir,
                args.prepare_dir,
                mask_ignored_regions=True,
                run_mode=args.mode,
            )
            print(f"Prepared RF-DETR COCO view at {args.prepare_dir}: excluded={prep['excluded_annotations']}")
        if args.archive_zip:
            out_zip = create_exploratory_upload_archive(args.bundle_dir, args.archive_zip)
            print(f"Created upload archive: {out_zip} (sha256={sha256_file(out_zip)})")
        print(json.dumps(report, indent=2))
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(_main())
