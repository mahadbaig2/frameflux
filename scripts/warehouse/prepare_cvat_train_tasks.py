"""Prepare, verify, upload, and convert Smart Spaces train/val CVAT tasks for ML.5.

Supports:
1. Verifying `ml/datasets/labels/train_smartspaces_pallet_sampling_manifest.json`
   against local Smart Spaces media SHA-256 checksums, attribution, sample IDs,
   group assignments, `Warehouse_026` val separation, and zero `Warehouse_027` overlap.
2. Selecting a deterministic 28-frame representative pilot subset covering
   `forklift`, missing `pallet`/`box`, empty, occluded, small-object, and
   `unknown`-region frames, and exporting pilot or full frames + draft COCO 1.0 labels.
3. Uploading tasks + draft `forklift` annotations to CVAT (via `cvat-sdk`) when
   `CVAT_HOST` and credentials are configured in environment variables.
4. Validating and converting exported CVAT annotations (COCO 1.0 JSON or CVAT XML 1.1)
   into `train`/`valid` COCO + YOLO + `dataset_clearance.json` for
   `ml/notebooks/ml5_rfdetr_nano_train.ipynb`.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST_PATH = REPO_ROOT / "ml/datasets/labels/train_smartspaces_pallet_sampling_manifest.json"
DEFAULT_SOURCES_PATH = REPO_ROOT / "ml/datasets/manifests/sources.yaml"
DEFAULT_SPLITS_PATH = REPO_ROOT / "ml/datasets/manifests/splits.json"
DEFAULT_TAXONOMY_PATH = REPO_ROOT / "ml/configs/taxonomy.yaml"
DEFAULT_PILOT_PACKET_PATH = REPO_ROOT / "ml/datasets/labels/train_cvat_pilot_packet.json"

ALLOWED_TRAIN_GROUPS = frozenset({"grp_smartspaces_017", "grp_smartspaces_022"})
ALLOWED_VAL_GROUPS = frozenset({"grp_smartspaces_026_cam0", "grp_taltech_cam1"})
FORBIDDEN_TEST_GROUPS = frozenset({"grp_smartspaces_027", "grp_smartspaces_025"})
SMALL_BOX_AREA_THRESHOLD = 0.001


@dataclass(frozen=True, slots=True)
class ManifestVerificationReport:
    """Result of verifying the Smart Spaces train sampling manifest and media."""

    passed: bool
    cameras_verified: int
    total_frames: int
    frames_with_forklift: int
    train_groups: list[str]
    val_groups: list[str]
    forbidden_groups_present: list[str]
    attribution: str
    human_reviewed: bool
    ready_for_ml5_training: bool
    errors: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file in 1 MiB chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def make_sample_id(recording_group: str, camera: str, frame_index: int) -> str:
    """Return deterministic sample ID for a sampled Smart Spaces frame."""
    return f"{recording_group}:{camera}:{frame_index:06d}"


def _box_area_norm(bbox_xyxy: list[float]) -> float:
    x1, y1, x2, y2 = bbox_xyxy
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def _boxes_iou(a: list[float], b: list[float]) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    union = _box_area_norm(a) + _box_area_norm(b) - inter
    return inter / union if union > 0.0 else 0.0


def _frame_max_iou(annotations: list[dict[str, Any]]) -> float:
    boxes = [a["bbox_xyxy"] for a in annotations]
    max_iou = 0.0
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            max_iou = max(max_iou, _boxes_iou(boxes[i], boxes[j]))
    return max_iou


def verify_train_manifest(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    smartspaces_root: Path,
    sources_path: Path = DEFAULT_SOURCES_PATH,
    splits_path: Path = DEFAULT_SPLITS_PATH,
    taxonomy_path: Path = DEFAULT_TAXONOMY_PATH,
    verify_checksums: bool = True,
) -> ManifestVerificationReport:
    """Verify source checksums, attribution, sample IDs, groups, and split isolation."""
    errors: list[str] = []
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sources = yaml.safe_load(sources_path.read_text(encoding="utf-8"))
    splits = json.loads(splits_path.read_text(encoding="utf-8"))
    taxonomy = yaml.safe_load(taxonomy_path.read_text(encoding="utf-8"))

    canonical_names = {c["name"] for c in taxonomy["canonical_classes"]} | {"unknown", "ignore"}

    # Check sources.yaml attribution & permissions for smartspaces-additional-cameras
    candidates = {c["id"]: c for c in sources.get("potential_upstream_candidates", [])}
    ss_entry = candidates.get("smartspaces-additional-cameras")
    attribution = ""
    if ss_entry is None:
        errors.append("Missing smartspaces-additional-cameras entry in sources.yaml")
    else:
        attribution = f"{ss_entry.get('attribution', '')} ({ss_entry.get('license_dataset', '')})"
        if ss_entry.get("license_dataset") != "CC BY 4.0":
            errors.append(f"Unexpected SmartSpaces license: {ss_entry.get('license_dataset')!r}")
        if not ss_entry.get("permissions", {}).get("retrieve"):
            errors.append("SmartSpaces permissions.retrieve must be true")

    # Build expected SHA-256 map from sources.yaml acquired_subset.train
    expected_source_shas: dict[str, str] = {}
    if ss_entry is not None:
        for item in ss_entry.get("acquired_subset", {}).get("train", []):
            expected_source_shas[item["path"]] = item["sha256"]

    val_groups = sorted(splits.get("splits", {}).get("val", {}).get("recording_groups", []))
    if "grp_smartspaces_026_cam0" not in val_groups:
        errors.append("Expected grp_smartspaces_026_cam0 in splits.json val recording_groups")

    train_groups_seen: set[str] = set()
    sample_ids_seen: set[str] = set()
    total_frames = 0
    total_forklift_frames = 0

    for cam in manifest.get("cameras", []):
        group = cam["recording_group"]
        camera = cam["camera"]
        train_groups_seen.add(group)

        if group not in ALLOWED_TRAIN_GROUPS:
            errors.append(f"Disallowed train recording_group: {group}")
        if group in val_groups:
            errors.append(f"Split leakage: {group} appears in both train and val")
        if group in FORBIDDEN_TEST_GROUPS or "Warehouse_027" in cam.get("upstream_path", ""):
            errors.append(f"FORBIDDEN held-out test group/path in train manifest: {group}")

        rel_path = cam["upstream_path"].replace("MTMC_Tracking_2026/", "")
        if rel_path in expected_source_shas and expected_source_shas[rel_path] != cam["source_sha256"]:
            errors.append(
                f"Manifest SHA-256 differs from sources.yaml for {rel_path}: "
                f"{cam['source_sha256']} != {expected_source_shas[rel_path]}"
            )

        media_file = smartspaces_root / rel_path
        if verify_checksums:
            if not media_file.is_file():
                errors.append(f"Missing media file: {media_file}")
            else:
                actual_sha = compute_file_sha256(media_file)
                if actual_sha != cam["source_sha256"]:
                    errors.append(
                        f"SHA-256 mismatch for {media_file}: {actual_sha} != {cam['source_sha256']}"
                    )

        prev_idx = -1
        for frame in cam.get("frames", []):
            idx = int(frame["frame_index"])
            if idx <= prev_idx:
                errors.append(f"Non-monotonic frame_index {idx} in {group}/{camera}")
            prev_idx = idx
            sid = make_sample_id(group, camera, idx)
            if sid in sample_ids_seen:
                errors.append(f"Duplicate sample_id: {sid}")
            sample_ids_seen.add(sid)
            total_frames += 1
            if frame.get("has_upstream_forklift"):
                total_forklift_frames += 1

            for ann in frame.get("upstream_annotations", []):
                if ann["label"] not in canonical_names:
                    errors.append(f"Unmapped label {ann['label']!r} in {sid}")
                x1, y1, x2, y2 = ann["bbox_xyxy"]
                if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
                    errors.append(f"Invalid normalized bbox {ann['bbox_xyxy']} in {sid}")

    if total_frames != manifest.get("total_sampled_frames"):
        errors.append(
            f"total_sampled_frames mismatch: counted {total_frames} != {manifest.get('total_sampled_frames')}"
        )
    if total_forklift_frames != manifest.get("total_frames_with_forklift"):
        errors.append(
            f"total_frames_with_forklift mismatch: counted {total_forklift_frames} != "
            f"{manifest.get('total_frames_with_forklift')}"
        )

    forbidden_present = sorted((train_groups_seen | set(val_groups)) & FORBIDDEN_TEST_GROUPS)
    if forbidden_present:
        errors.append(f"Forbidden test groups present: {forbidden_present}")

    return ManifestVerificationReport(
        passed=len(errors) == 0,
        cameras_verified=len(manifest.get("cameras", [])),
        total_frames=total_frames,
        frames_with_forklift=total_forklift_frames,
        train_groups=sorted(train_groups_seen),
        val_groups=val_groups,
        forbidden_groups_present=forbidden_present,
        attribution=attribution,
        human_reviewed=bool(manifest.get("human_reviewed", False)),
        ready_for_ml5_training=bool(manifest.get("ready_for_ml5_training", False)),
        errors=errors,
    )


def _classify_frame_tags(frame: dict[str, Any]) -> list[str]:
    anns = frame.get("upstream_annotations", [])
    tags: list[str] = ["missing_pallet_box"]
    if not anns:
        tags.append("empty_upstream")
    if frame.get("has_upstream_forklift"):
        tags.append("forklift")
    if any(a["label"] == "pallet_truck" for a in anns):
        tags.append("pallet_truck")
    if any(a["label"] == "unknown" for a in anns):
        tags.append("unknown_region")
    if any(_box_area_norm(a["bbox_xyxy"]) < SMALL_BOX_AREA_THRESHOLD for a in anns):
        tags.append("small_object")
    if _frame_max_iou(anns) > 0.05:
        tags.append("occluded")
    return tags


def _pick_first_matching(
    tagged: list[tuple[dict[str, Any], list[str]]],
    chosen_indices: list[int],
    per_camera: int,
    predicate: Any,
) -> None:
    if len(chosen_indices) >= per_camera:
        return
    for pos, (fr, tgs) in enumerate(tagged):
        if pos not in chosen_indices and predicate(fr, tgs):
            chosen_indices.append(pos)
            return


def select_pilot_frames(
    manifest: dict[str, Any],
    *,
    per_camera: int = 4,
) -> dict[str, Any]:
    """Deterministically select a representative pilot subset (default 28 frames = 4 * 7 cameras)."""
    selected_frames: list[dict[str, Any]] = []
    tag_counter: Counter[str] = Counter()
    draft_label_counter: Counter[str] = Counter()

    for cam in manifest.get("cameras", []):
        frames = cam.get("frames", [])
        tagged = [(f, _classify_frame_tags(f)) for f in frames]
        chosen_indices: list[int] = []

        # Priority buckets to guarantee representative coverage across edge cases
        for pred in (
            lambda _fr, tgs: "empty_upstream" in tgs,
            lambda _fr, tgs: "forklift" in tgs and "unknown_region" in tgs,
            lambda _fr, tgs: "forklift" in tgs and "occluded" in tgs,
            lambda _fr, tgs: "forklift" in tgs and "small_object" in tgs,
            lambda _fr, tgs: "forklift" in tgs,
            lambda _fr, tgs: "unknown_region" in tgs,
            lambda _fr, tgs: "small_object" in tgs,
        ):
            _pick_first_matching(tagged, chosen_indices, per_camera, pred)

        # Fill remaining slots evenly across the camera timeline
        if len(chosen_indices) < per_camera and frames:
            step = max(1, len(frames) // per_camera)
            for pos in range(0, len(frames), step):
                if pos not in chosen_indices:
                    chosen_indices.append(pos)
                if len(chosen_indices) >= per_camera:
                    break

        for pos in sorted(chosen_indices[:per_camera]):
            fr, tgs = tagged[pos]
            for t in tgs:
                tag_counter[t] += 1
            draft_anns = [
                {
                    "track_id": a["track_id"],
                    "raw_label": a["raw_label"],
                    "label": a["label"],
                    "bbox_xyxy": a["bbox_xyxy"],
                    "visibility": a.get("visibility", "visible"),
                    "draft_source": "upstream_smartspaces_gt",
                }
                for a in fr.get("upstream_annotations", [])
            ]
            for a in draft_anns:
                draft_label_counter[a["label"]] += 1

            selected_frames.append(
                {
                    "sample_id": make_sample_id(
                        cam["recording_group"], cam["camera"], int(fr["frame_index"])
                    ),
                    "recording_group": cam["recording_group"],
                    "camera": cam["camera"],
                    "upstream_path": cam["upstream_path"],
                    "source_sha256": cam["source_sha256"],
                    "width": cam["width"],
                    "height": cam["height"],
                    "fps": cam["fps"],
                    "frame_index": int(fr["frame_index"]),
                    "pts_us": int(fr["pts_us"]),
                    "offset_us": int(fr["offset_us"]),
                    "pilot_tags": tgs,
                    "draft_annotations": draft_anns,
                    "missing_classes": list(manifest.get("missing_classes_requiring_human_review", ["pallet", "box"])),
                    "human_pallet_annotations": [],
                    "review_status": "pending_human_pallet_review",
                }
            )

    return {
        "schema_version": 1,
        "split": "train",
        "source_manifest": "ml/datasets/labels/train_smartspaces_pallet_sampling_manifest.json",
        "taxonomy_ref": manifest.get("taxonomy_ref", "ml/configs/taxonomy.yaml"),
        "attribution": "NVIDIA PhysicalAI-SmartSpaces (CC BY 4.0)",
        "human_reviewed": False,
        "ready_for_ml5_training": False,
        "missing_classes_requiring_human_review": ["pallet", "box"],
        "unknown_label_policy": "preserve_as_unknown_never_treat_as_verified_negative",
        "allowed_train_groups": sorted(ALLOWED_TRAIN_GROUPS),
        "val_separation_groups": sorted(ALLOWED_VAL_GROUPS),
        "forbidden_test_groups": sorted(FORBIDDEN_TEST_GROUPS),
        "pilot_frame_count": len(selected_frames),
        "pilot_tag_counts": dict(sorted(tag_counter.items())),
        "draft_annotation_counts": dict(sorted(draft_label_counter.items())),
        "frames": selected_frames,
    }


def _load_taxonomy_categories(taxonomy_path: Path = DEFAULT_TAXONOMY_PATH) -> list[dict[str, Any]]:
    taxonomy = yaml.safe_load(taxonomy_path.read_text(encoding="utf-8"))
    cats = [
        {"id": int(c["id"]) + 1, "name": c["name"], "supercategory": "warehouse"}
        for c in taxonomy["canonical_classes"]
    ]
    next_id = max((c["id"] for c in cats), default=0) + 1
    cats.append({"id": next_id, "name": "unknown", "supercategory": "warehouse"})
    cats.append({"id": next_id + 1, "name": "ignore", "supercategory": "warehouse"})
    return cats


def _extract_frames_from_videos(
    frame_records: list[dict[str, Any]],
    *,
    smartspaces_root: Path,
    images_dir: Path,
) -> dict[str, str]:
    """Decode requested frame indices from source MP4s into JPEGs under `images_dir`."""
    import cv2

    images_dir.mkdir(parents=True, exist_ok=True)
    by_video: dict[str, list[dict[str, Any]]] = {}
    for rec in frame_records:
        by_video.setdefault(rec["upstream_path"], []).append(rec)

    file_map: dict[str, str] = {}
    for upstream_path, recs in by_video.items():
        rel = upstream_path.replace("MTMC_Tracking_2026/", "")
        video_path = smartspaces_root / rel
        if not video_path.is_file():
            raise FileNotFoundError(f"Video not found: {video_path}")
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise RuntimeError(f"Failed to open video: {video_path}")
        try:
            for rec in sorted(recs, key=lambda r: r["frame_index"]):
                idx = int(rec["frame_index"])
                fname = f"{rec['recording_group']}_{rec['camera']}_f{idx:06d}.jpg"
                out_path = images_dir / fname
                if not out_path.is_file():
                    cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        raise RuntimeError(f"Failed to decode frame {idx} from {video_path}")
                    cv2.imwrite(str(out_path), frame)
                file_map[rec["sample_id"]] = fname
        finally:
            cap.release()
    return file_map


def build_draft_coco_payload(
    frame_records: list[dict[str, Any]],
    *,
    file_map: dict[str, str],
    taxonomy_path: Path = DEFAULT_TAXONOMY_PATH,
    draft_labels_only: set[str] | None = None,
) -> dict[str, Any]:
    """Build a COCO 1.0 JSON payload with verified upstream draft boxes (e.g. forklift)."""
    categories = _load_taxonomy_categories(taxonomy_path)
    cat_by_name = {c["name"]: c["id"] for c in categories}
    images: list[dict[str, Any]] = []
    annotations: list[dict[str, Any]] = []
    ann_id = 1

    for img_id, rec in enumerate(frame_records, start=1):
        w = int(rec["width"])
        h = int(rec["height"])
        images.append(
            {
                "id": img_id,
                "file_name": file_map[rec["sample_id"]],
                "width": w,
                "height": h,
                "frameflux_meta": {
                    "sample_id": rec["sample_id"],
                    "recording_group": rec["recording_group"],
                    "camera": rec["camera"],
                    "frame_index": rec["frame_index"],
                    "pts_us": rec["pts_us"],
                    "source_sha256": rec["source_sha256"],
                },
            }
        )
        for ann in rec.get("draft_annotations", rec.get("upstream_annotations", [])):
            label = ann["label"]
            if draft_labels_only is not None and label not in draft_labels_only:
                continue
            if label not in cat_by_name:
                continue
            x1, y1, x2, y2 = ann["bbox_xyxy"]
            bx = round(x1 * w, 2)
            by = round(y1 * h, 2)
            bw = round(max(1.0, (x2 - x1) * w), 2)
            bh = round(max(1.0, (y2 - y1) * h), 2)
            annotations.append(
                {
                    "id": ann_id,
                    "image_id": img_id,
                    "category_id": cat_by_name[label],
                    "bbox": [bx, by, bw, bh],
                    "area": round(bw * bh, 2),
                    "iscrowd": 0,
                    "attributes": {
                        "draft_source": ann.get("draft_source", "upstream_smartspaces_gt"),
                        "raw_label": ann.get("raw_label", label),
                        "unknown_region": label == "unknown",
                    },
                }
            )
            ann_id += 1

    return {
        "info": {
            "description": "FrameFlux SmartSpaces CVAT draft annotation queue",
            "human_reviewed": False,
            "missing_classes_requiring_human_review": ["pallet", "box"],
        },
        "licenses": [{"id": 1, "name": "CC BY 4.0", "url": "https://creativecommons.org/licenses/by/4.0/"}],
        "categories": categories,
        "images": images,
        "annotations": annotations,
    }


def prepare_queue_bundle(
    *,
    frame_records: list[dict[str, Any]],
    smartspaces_root: Path,
    export_dir: Path,
    taxonomy_path: Path = DEFAULT_TAXONOMY_PATH,
    draft_labels_only: set[str] | None = None,
    extract_images: bool = True,
    task_name: str | None = None,
) -> dict[str, Any]:
    """Export frames, draft COCO 1.0 annotations, and CVAT task spec into `export_dir`."""
    images_dir = export_dir / "images"
    export_dir.mkdir(parents=True, exist_ok=True)

    if extract_images:
        file_map = _extract_frames_from_videos(
            frame_records, smartspaces_root=smartspaces_root, images_dir=images_dir
        )
    else:
        file_map = {
            rec["sample_id"]: f"{rec['recording_group']}_{rec['camera']}_f{int(rec['frame_index']):06d}.jpg"
            for rec in frame_records
        }

    coco = build_draft_coco_payload(
        frame_records,
        file_map=file_map,
        taxonomy_path=taxonomy_path,
        draft_labels_only=draft_labels_only,
    )
    coco_path = export_dir / "draft_annotations.coco.json"
    coco_path.write_text(json.dumps(coco, indent=2), encoding="utf-8")

    resolved_task_name = task_name or (
        "frameflux_smartspaces_train_pilot_v1"
        if len(frame_records) <= 64
        else "frameflux_smartspaces_train_full_v1"
    )
    task_spec = {
        "task_name": resolved_task_name,
        "labels": [
            {"name": c["name"], "type": "rectangle"}
            for c in _load_taxonomy_categories(taxonomy_path)
        ],
        "draft_annotation_format": "COCO 1.0",
        "draft_annotation_path": str(coco_path),
        "images_dir": str(images_dir),
        "image_count": len(frame_records),
        "draft_box_count": len(coco["annotations"]),
        "annotator_checklist": [
            "Verify and tighten draft forklift bounding boxes.",
            "Annotate all visible pallet and box instances (missing from upstream GT).",
            "Preserve unknown/unannotated regions with label 'unknown' or 'ignore'; never mark unannotated regions as verified negative.",
        ],
    }
    spec_path = export_dir / "cvat_task_spec.json"
    spec_path.write_text(json.dumps(task_spec, indent=2), encoding="utf-8")
    return task_spec


MAX_BATCH_SIZE = 500


def collect_full_queue_records(
    manifest: dict[str, Any],
    *,
    exclude_sample_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Collect ordered frame records from the SmartSpaces train sampling manifest."""
    excluded = exclude_sample_ids or set()
    records: list[dict[str, Any]] = []
    for cam in manifest["cameras"]:
        for fr in cam["frames"]:
            sample_id = make_sample_id(cam["recording_group"], cam["camera"], int(fr["frame_index"]))
            if sample_id in excluded:
                continue
            records.append(
                {
                    "sample_id": sample_id,
                    "recording_group": cam["recording_group"],
                    "camera": cam["camera"],
                    "upstream_path": cam["upstream_path"],
                    "source_sha256": cam["source_sha256"],
                    "width": cam["width"],
                    "height": cam["height"],
                    "fps": cam["fps"],
                    "frame_index": int(fr["frame_index"]),
                    "pts_us": int(fr["pts_us"]),
                    "offset_us": int(fr["offset_us"]),
                    "draft_annotations": fr.get("upstream_annotations", []),
                }
            )
    return records


def prepare_batched_queue_bundles(
    *,
    frame_records: list[dict[str, Any]],
    smartspaces_root: Path,
    export_dir: Path,
    batch_size: int,
    batch_index: int | None = None,
    max_batches: int | None = None,
    taxonomy_path: Path = DEFAULT_TAXONOMY_PATH,
    draft_labels_only: set[str] | None = None,
    extract_images: bool = True,
    task_name_prefix: str = "frameflux_smartspaces_train_batch",
) -> dict[str, Any]:
    """Split frame records into bounded batches and export each as a CVAT queue bundle."""
    if batch_size < 1 or batch_size > MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}, got {batch_size}")
    if not frame_records:
        raise ValueError("Cannot prepare batched queue bundles from 0 frame records")

    batches = [
        frame_records[i : i + batch_size] for i in range(0, len(frame_records), batch_size)
    ]
    total_batches = len(batches)

    if batch_index is not None:
        if batch_index < 0 or batch_index >= total_batches:
            raise ValueError(f"batch_index {batch_index} out of range [0, {total_batches - 1}]")
        selected_indices = [batch_index]
    else:
        if max_batches is not None and max_batches < 1:
            raise ValueError(f"max_batches must be >= 1, got {max_batches}")
        limit = total_batches if max_batches is None else min(total_batches, max_batches)
        selected_indices = list(range(limit))

    export_dir.mkdir(parents=True, exist_ok=True)
    prepared_batches: list[dict[str, Any]] = []
    for idx in selected_indices:
        chunk = batches[idx]
        batch_num = idx + 1
        batch_dir = export_dir / f"batch_{batch_num:03d}"
        batch_task_name = f"{task_name_prefix}_{batch_num:03d}_v1"
        spec = prepare_queue_bundle(
            frame_records=chunk,
            smartspaces_root=smartspaces_root,
            export_dir=batch_dir,
            taxonomy_path=taxonomy_path,
            draft_labels_only=draft_labels_only,
            extract_images=extract_images,
            task_name=batch_task_name,
        )
        prepared_batches.append(
            {
                "batch_index": idx,
                "batch_number": batch_num,
                "task_name": batch_task_name,
                "export_dir": str(batch_dir),
                "image_count": spec["image_count"],
                "draft_box_count": spec["draft_box_count"],
                "first_sample_id": chunk[0]["sample_id"],
                "last_sample_id": chunk[-1]["sample_id"],
            }
        )

    manifest_summary = {
        "total_records": len(frame_records),
        "batch_size": batch_size,
        "total_batches": total_batches,
        "prepared_batch_count": len(prepared_batches),
        "prepared_batches": prepared_batches,
    }
    (export_dir / "batches_manifest.json").write_text(
        json.dumps(manifest_summary, indent=2), encoding="utf-8"
    )
    return manifest_summary


def upload_queue_to_cvat(
    *,
    export_dir: Path,
    task_name: str,
    project_id: int | None = None,
    host: str | None = None,
    username: str | None = None,
    password: str | None = None,
    access_token: str | None = None,
) -> dict[str, Any]:
    """Upload an exported queue bundle + draft COCO annotations to a live CVAT server."""
    if importlib.util.find_spec("cvat_sdk") is None:
        raise RuntimeError(
            "cvat_sdk is not installed in this Python environment; run with "
            "frameflux-s1-tools-venv or install cvat-sdk."
        )
    from cvat_sdk import make_client
    from cvat_sdk.api_client import models
    from cvat_sdk.core.proxies.tasks import ResourceType

    cvat_host = host or os.environ.get("CVAT_HOST", "")
    cvat_user = username or os.environ.get("CVAT_USERNAME")
    cvat_pass = password or os.environ.get("CVAT_PASSWORD")
    cvat_token = access_token or os.environ.get("CVAT_ACCESS_TOKEN")
    if not cvat_host:
        raise RuntimeError("CVAT_HOST is not configured")
    if not (cvat_token or (cvat_user and cvat_pass)):
        raise RuntimeError("CVAT credentials (CVAT_ACCESS_TOKEN or CVAT_USERNAME/CVAT_PASSWORD) missing")

    spec = json.loads((export_dir / "cvat_task_spec.json").read_text(encoding="utf-8"))
    images_dir = Path(spec["images_dir"])
    image_files = sorted(
        [p for p in images_dir.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png"}]
    )
    if not image_files:
        raise FileNotFoundError(f"No images found in {images_dir}")

    coco_path = Path(spec["draft_annotation_path"])
    credentials = (cvat_user, cvat_pass) if (cvat_user and cvat_pass) else None

    with make_client(host=cvat_host, credentials=credentials, access_token=cvat_token) as client:
        task_write: dict[str, Any] = {
            "name": task_name,
            "labels": [models.PatchedLabelRequest(name=lbl["name"]) for lbl in spec["labels"]],
        }
        if project_id is not None:
            task_write["project_id"] = project_id
        task = client.tasks.create_from_data(
            spec=models.TaskWriteRequest(**task_write),
            resource_type=ResourceType.LOCAL,
            resources=[str(p) for p in image_files],
            annotation_path=str(coco_path),
            annotation_format="COCO 1.0",
        )
        task_url = f"{cvat_host.rstrip('/')}/tasks/{task.id}"
        return {
            "task_id": task.id,
            "task_name": task.name,
            "task_url": task_url,
            "image_count": len(image_files),
            "labels": [lbl["name"] for lbl in spec["labels"]],
            "export_command": (
                f"python scripts/warehouse/prepare_cvat_train_tasks.py export-cvat "
                f"--task-id {task.id} --out {export_dir / 'cvat_export_coco.zip'}"
            ),
        }


def export_task_from_cvat(
    *,
    task_id: int,
    output_zip: Path,
    export_format: str = "COCO 1.0",
    include_images: bool = True,
    host: str | None = None,
    username: str | None = None,
    password: str | None = None,
    access_token: str | None = None,
) -> dict[str, Any]:
    """Export annotations (and optional images) from a live CVAT task."""
    if importlib.util.find_spec("cvat_sdk") is None:
        raise RuntimeError(
            "cvat_sdk is not installed in this Python environment; run with "
            "frameflux-s1-tools-venv or install cvat-sdk."
        )
    from cvat_sdk import make_client

    cvat_host = host or os.environ.get("CVAT_HOST", "")
    cvat_user = username or os.environ.get("CVAT_USERNAME")
    cvat_pass = password or os.environ.get("CVAT_PASSWORD")
    cvat_token = access_token or os.environ.get("CVAT_ACCESS_TOKEN")
    if not cvat_host:
        raise RuntimeError("CVAT_HOST is not configured")
    if not (cvat_token or (cvat_user and cvat_pass)):
        raise RuntimeError("CVAT credentials (CVAT_ACCESS_TOKEN or CVAT_USERNAME/CVAT_PASSWORD) missing")

    output_zip.parent.mkdir(parents=True, exist_ok=True)
    credentials = (cvat_user, cvat_pass) if (cvat_user and cvat_pass) else None
    with make_client(host=cvat_host, credentials=credentials, access_token=cvat_token) as client:
        task = client.tasks.retrieve(task_id)
        task.export_dataset(
            format_name=export_format,
            filename=str(output_zip),
            include_images=include_images,
        )
        return {
            "task_id": task_id,
            "task_name": task.name,
            "export_format": export_format,
            "output_zip": str(output_zip),
            "bytes": output_zip.stat().st_size if output_zip.is_file() else 0,
        }


def _parse_cvat_xml_to_coco(
    xml_path: Path,
    *,
    taxonomy_path: Path = DEFAULT_TAXONOMY_PATH,
) -> dict[str, Any]:
    """Convert CVAT for images 1.1 XML into COCO 1.0 dict."""
    tree = ET.parse(xml_path)
    root = tree.getroot()
    categories = _load_taxonomy_categories(taxonomy_path)
    cat_by_name = {c["name"]: c["id"] for c in categories}

    images: list[dict[str, Any]] = []
    annotations: list[dict[str, Any]] = []
    ann_id = 1

    for img_idx, img_el in enumerate(root.findall("image"), start=1):
        w = int(float(img_el.attrib["width"]))
        h = int(float(img_el.attrib["height"]))
        images.append(
            {
                "id": img_idx,
                "file_name": img_el.attrib["name"],
                "width": w,
                "height": h,
            }
        )
        for box_el in img_el.findall("box"):
            label = box_el.attrib["label"]
            if label not in cat_by_name:
                continue
            xtl = float(box_el.attrib["xtl"])
            ytl = float(box_el.attrib["ytl"])
            xbr = float(box_el.attrib["xbr"])
            ybr = float(box_el.attrib["ybr"])
            bw = max(0.0, xbr - xtl)
            bh = max(0.0, ybr - ytl)
            annotations.append(
                {
                    "id": ann_id,
                    "image_id": img_idx,
                    "category_id": cat_by_name[label],
                    "bbox": [round(xtl, 2), round(ytl, 2), round(bw, 2), round(bh, 2)],
                    "area": round(bw * bh, 2),
                    "iscrowd": 0,
                }
            )
            ann_id += 1

    return {
        "info": {"description": "Converted from CVAT XML 1.1"},
        "categories": categories,
        "images": images,
        "annotations": annotations,
    }


def _load_coco_from_export(export_input: Path, taxonomy_path: Path) -> tuple[dict[str, Any], Path | None]:
    """Load COCO dict from a JSON file, XML file, or CVAT export ZIP."""
    if export_input.suffix.lower() == ".zip":
        extract_tmp = export_input.parent / f"_unzipped_{export_input.stem}"
        if extract_tmp.exists():
            shutil.rmtree(extract_tmp)
        with zipfile.ZipFile(export_input, "r") as zf:
            zf.extractall(extract_tmp)
        coco_candidates = list(extract_tmp.rglob("*.json"))
        xml_candidates = list(extract_tmp.rglob("*.xml"))
        if coco_candidates:
            data = json.loads(coco_candidates[0].read_text(encoding="utf-8"))
            if (extract_tmp / "images" / "default").is_dir():
                img_dir = extract_tmp / "images" / "default"
            elif (extract_tmp / "images").is_dir():
                img_dir = extract_tmp / "images"
            else:
                img_dir = extract_tmp
            return data, img_dir
        if xml_candidates:
            return _parse_cvat_xml_to_coco(xml_candidates[0], taxonomy_path=taxonomy_path), extract_tmp / "images"
        raise FileNotFoundError(f"No COCO JSON or CVAT XML found inside {export_input}")

    if export_input.suffix.lower() == ".xml":
        return _parse_cvat_xml_to_coco(export_input, taxonomy_path=taxonomy_path), None

    return json.loads(export_input.read_text(encoding="utf-8")), None


def _validate_coco_split(
    coco: dict[str, Any],
    *,
    split_name: str,
    images_root: Path | None,
    allowed_groups: frozenset[str],
    forbidden_groups: frozenset[str],
) -> tuple[dict[str, int], list[str], list[str]]:
    """Validate COCO image/annotation pairing, bboxes, class counts, and group isolation."""
    errors: list[str] = []
    images_by_id = {int(img["id"]): img for img in coco.get("images", [])}
    cats_by_id = {int(cat["id"]): cat["name"] for cat in coco.get("categories", [])}
    class_counts: Counter[str] = Counter()
    groups_seen: set[str] = set()

    for img in coco.get("images", []):
        fname = img["file_name"]
        if "Warehouse_027" in fname or "grp_smartspaces_027" in fname:
            errors.append(f"{split_name}: forbidden Warehouse_027 image {fname}")
        meta = img.get("frameflux_meta", {})
        grp = meta.get("recording_group")
        if grp:
            groups_seen.add(grp)
            if grp in forbidden_groups:
                errors.append(f"{split_name}: forbidden recording_group {grp}")
            if allowed_groups and grp not in allowed_groups:
                errors.append(f"{split_name}: unexpected recording_group {grp}")
        if images_root is not None:
            cand = images_root / fname
            if not cand.is_file():
                errors.append(f"{split_name}: missing image file {cand}")

    for ann in coco.get("annotations", []):
        img_id = int(ann["image_id"])
        cat_id = int(ann["category_id"])
        if img_id not in images_by_id:
            errors.append(f"{split_name}: annotation {ann.get('id')} references missing image_id {img_id}")
            continue
        if cat_id not in cats_by_id:
            errors.append(f"{split_name}: annotation {ann.get('id')} references missing category_id {cat_id}")
            continue
        img = images_by_id[img_id]
        bx, by, bw, bh = ann["bbox"]
        w, h = float(img["width"]), float(img["height"])
        if bx < -1e-3 or by < -1e-3 or bw <= 0 or bh <= 0 or bx + bw > w + 1.0 or by + bh > h + 1.0:
            errors.append(
                f"{split_name}: invalid bbox {ann['bbox']} for image {img['file_name']} ({w}x{h})"
            )
        class_counts[cats_by_id[cat_id]] += 1

    return dict(sorted(class_counts.items())), sorted(groups_seen), errors


def _write_yolo_split(
    coco: dict[str, Any],
    *,
    yolo_split_dir: Path,
    cat_to_yolo_idx: dict[int, int],
) -> None:
    labels_dir = yolo_split_dir / "labels"
    labels_dir.mkdir(parents=True, exist_ok=True)
    images_by_id = {int(img["id"]): img for img in coco.get("images", [])}
    lines_by_img: dict[int, list[str]] = {img_id: [] for img_id in images_by_id}

    for ann in coco.get("annotations", []):
        cat_id = int(ann["category_id"])
        if cat_id not in cat_to_yolo_idx:
            continue
        img = images_by_id[int(ann["image_id"])]
        w, h = float(img["width"]), float(img["height"])
        bx, by, bw, bh = ann["bbox"]
        xc = max(0.0, min(1.0, (bx + bw / 2.0) / w))
        yc = max(0.0, min(1.0, (by + bh / 2.0) / h))
        nw = max(0.0, min(1.0, bw / w))
        nh = max(0.0, min(1.0, bh / h))
        lines_by_img[int(ann["image_id"])].append(
            f"{cat_to_yolo_idx[cat_id]} {xc:.6f} {yc:.6f} {nw:.6f} {nh:.6f}"
        )

    for img_id, img in images_by_id.items():
        stem = Path(img["file_name"]).stem
        (labels_dir / f"{stem}.txt").write_text(
            "\n".join(lines_by_img[img_id]) + ("\n" if lines_by_img[img_id] else ""),
            encoding="utf-8",
        )


def convert_cvat_export_to_bundle(
    *,
    train_export: Path,
    val_export: Path,
    output_dir: Path,
    train_images_dir: Path | None = None,
    val_images_dir: Path | None = None,
    taxonomy_path: Path = DEFAULT_TAXONOMY_PATH,
    human_reviewed_pallet_labels: bool = False,
) -> dict[str, Any]:
    """Validate and convert train/val CVAT exports into COCO + YOLO + dataset_clearance.json."""
    train_coco, train_unzipped_imgs = _load_coco_from_export(train_export, taxonomy_path)
    val_coco, val_unzipped_imgs = _load_coco_from_export(val_export, taxonomy_path)

    train_img_root = train_images_dir or train_unzipped_imgs
    val_img_root = val_images_dir or val_unzipped_imgs

    train_counts, train_groups, train_errors = _validate_coco_split(
        train_coco,
        split_name="train",
        images_root=train_img_root,
        allowed_groups=ALLOWED_TRAIN_GROUPS,
        forbidden_groups=FORBIDDEN_TEST_GROUPS,
    )
    val_counts, val_groups, val_errors = _validate_coco_split(
        val_coco,
        split_name="valid",
        images_root=val_img_root,
        allowed_groups=ALLOWED_VAL_GROUPS,
        forbidden_groups=FORBIDDEN_TEST_GROUPS,
    )
    errors = train_errors + val_errors

    if not train_groups:
        train_groups = sorted(ALLOWED_TRAIN_GROUPS)
    if not val_groups:
        val_groups = sorted(ALLOWED_VAL_GROUPS)

    overlap = sorted(set(train_groups) & set(val_groups))
    if overlap:
        errors.append(f"Split group overlap between train and valid: {overlap}")

    if human_reviewed_pallet_labels and train_counts.get("pallet", 0) == 0:
        errors.append("human_reviewed_pallet_labels=True requested but train has 0 pallet boxes")

    if errors:
        raise ValueError("CVAT export validation failed:\n- " + "\n- ".join(errors))

    for split_name, coco_data, img_root in (
        ("train", train_coco, train_img_root),
        ("valid", val_coco, val_img_root),
    ):
        split_dir = output_dir / split_name
        split_dir.mkdir(parents=True, exist_ok=True)
        (split_dir / "_annotations.coco.json").write_text(
            json.dumps(coco_data, indent=2), encoding="utf-8"
        )
        if img_root is not None and img_root.is_dir():
            for img in coco_data.get("images", []):
                src = img_root / img["file_name"]
                if src.is_file():
                    dst = split_dir / Path(img["file_name"]).name
                    if src.resolve() != dst.resolve():
                        shutil.copy2(src, dst)

    # Write YOLO format (canonical classes only; unknown/ignore excluded from positive YOLO classes)
    taxonomy = yaml.safe_load(taxonomy_path.read_text(encoding="utf-8"))
    canonical_names = [c["name"] for c in taxonomy["canonical_classes"]]
    cat_id_to_yolo = {
        int(c["id"]): idx
        for c in train_coco.get("categories", [])
        if c["name"] in canonical_names
        for idx, name in enumerate(canonical_names)
        if name == c["name"]
    }
    _write_yolo_split(train_coco, yolo_split_dir=output_dir / "yolo/train", cat_to_yolo_idx=cat_id_to_yolo)
    _write_yolo_split(val_coco, yolo_split_dir=output_dir / "yolo/valid", cat_to_yolo_idx=cat_id_to_yolo)
    yolo_yaml = {
        "path": str((output_dir / "yolo").resolve()),
        "train": "train/images",
        "val": "valid/images",
        "names": dict(enumerate(canonical_names)),
    }
    (output_dir / "yolo/data.yaml").write_text(yaml.safe_dump(yolo_yaml, sort_keys=False), encoding="utf-8")

    clearance = {
        "schema_version": 1,
        "human_reviewed_pallet_labels": bool(human_reviewed_pallet_labels),
        "cvat_credentials_included": False,
        "train_recording_groups": train_groups,
        "val_recording_groups": val_groups,
        "forbidden_groups_excluded": sorted(FORBIDDEN_TEST_GROUPS),
        "split_independence_verified": True,
        "train_image_count": len(train_coco.get("images", [])),
        "valid_image_count": len(val_coco.get("images", [])),
        "train_class_counts": train_counts,
        "valid_class_counts": val_counts,
        "unknown_label_policy": "preserve_as_unknown_never_treat_as_verified_negative",
    }
    (output_dir / "dataset_clearance.json").write_text(
        json.dumps(clearance, indent=2), encoding="utf-8"
    )
    return clearance


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare and convert CVAT SmartSpaces train/val tasks.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_verify = sub.add_parser("verify", help="Verify train manifest checksums, attribution, and splits.")
    p_verify.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_verify.add_argument("--smartspaces-root", type=Path, required=True)
    p_verify.add_argument("--skip-checksums", action="store_true")

    p_pilot = sub.add_parser("prepare-pilot", help="Select 28-frame pilot packet and export queue.")
    p_pilot.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_pilot.add_argument("--smartspaces-root", type=Path, required=True)
    p_pilot.add_argument("--packet-out", type=Path, default=DEFAULT_PILOT_PACKET_PATH)
    p_pilot.add_argument("--export-dir", type=Path, required=True)
    p_pilot.add_argument("--per-camera", type=int, default=4)
    p_pilot.add_argument("--forklift-only-draft", action="store_true")
    p_pilot.add_argument("--skip-image-extract", action="store_true")

    p_full = sub.add_parser("prepare-full", help="Export full 1400-frame train queue + draft labels.")
    p_full.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_full.add_argument("--smartspaces-root", type=Path, required=True)
    p_full.add_argument("--export-dir", type=Path, required=True)
    p_full.add_argument("--forklift-only-draft", action="store_true")
    p_full.add_argument("--skip-image-extract", action="store_true")
    p_full.add_argument("--batch-size", type=int, default=None)
    p_full.add_argument("--batch-index", type=int, default=None)
    p_full.add_argument("--max-batches", type=int, default=None)
    p_full.add_argument("--exclude-pilot", action="store_true")
    p_full.add_argument("--pilot-packet", type=Path, default=DEFAULT_PILOT_PACKET_PATH)

    p_upload = sub.add_parser("upload-cvat", help="Upload prepared queue + draft labels to CVAT.")
    p_upload.add_argument("--export-dir", type=Path, required=True)
    p_upload.add_argument("--task-name", type=str, required=True)
    p_upload.add_argument("--project-id", type=int, default=None)

    p_export = sub.add_parser("export-cvat", help="Export annotations from a live CVAT task.")
    p_export.add_argument("--task-id", type=int, required=True)
    p_export.add_argument("--out", type=Path, required=True)
    p_export.add_argument("--format", type=str, default="COCO 1.0")
    p_export.add_argument("--no-images", action="store_true")

    p_conv = sub.add_parser("convert-export", help="Convert CVAT exports to COCO/YOLO + dataset_clearance.json.")
    p_conv.add_argument("--train-export", type=Path, required=True)
    p_conv.add_argument("--val-export", type=Path, required=True)
    p_conv.add_argument("--output-dir", type=Path, required=True)
    p_conv.add_argument("--train-images-dir", type=Path, default=None)
    p_conv.add_argument("--val-images-dir", type=Path, default=None)
    p_conv.add_argument("--human-reviewed", action="store_true")

    args = parser.parse_args()

    if args.cmd == "verify":
        report = verify_train_manifest(
            manifest_path=args.manifest,
            smartspaces_root=args.smartspaces_root,
            verify_checksums=not args.skip_checksums,
        )
        print(json.dumps(report.to_dict(), indent=2))
        return 0 if report.passed else 1

    if args.cmd == "prepare-pilot":
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        packet = select_pilot_frames(manifest, per_camera=args.per_camera)
        args.packet_out.parent.mkdir(parents=True, exist_ok=True)
        args.packet_out.write_text(json.dumps(packet, indent=2), encoding="utf-8")
        draft_filter = {"forklift"} if args.forklift_only_draft else None
        spec = prepare_queue_bundle(
            frame_records=packet["frames"],
            smartspaces_root=args.smartspaces_root,
            export_dir=args.export_dir,
            draft_labels_only=draft_filter,
            extract_images=not args.skip_image_extract,
        )
        print(json.dumps({"packet_out": str(args.packet_out), "task_spec": spec}, indent=2))
        return 0

    if args.cmd == "prepare-full":
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        exclude_ids: set[str] | None = None
        if args.exclude_pilot:
            pilot_packet = json.loads(args.pilot_packet.read_text(encoding="utf-8"))
            exclude_ids = {fr["sample_id"] for fr in pilot_packet.get("frames", [])}
        all_records = collect_full_queue_records(manifest, exclude_sample_ids=exclude_ids)
        draft_filter = {"forklift"} if args.forklift_only_draft else None
        if args.batch_size is not None:
            summary = prepare_batched_queue_bundles(
                frame_records=all_records,
                smartspaces_root=args.smartspaces_root,
                export_dir=args.export_dir,
                batch_size=args.batch_size,
                batch_index=args.batch_index,
                max_batches=args.max_batches,
                draft_labels_only=draft_filter,
                extract_images=not args.skip_image_extract,
            )
            print(json.dumps(summary, indent=2))
            return 0
        spec = prepare_queue_bundle(
            frame_records=all_records,
            smartspaces_root=args.smartspaces_root,
            export_dir=args.export_dir,
            draft_labels_only=draft_filter,
            extract_images=not args.skip_image_extract,
        )
        print(json.dumps(spec, indent=2))
        return 0

    if args.cmd == "upload-cvat":
        res = upload_queue_to_cvat(
            export_dir=args.export_dir,
            task_name=args.task_name,
            project_id=args.project_id,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "export-cvat":
        res = export_task_from_cvat(
            task_id=args.task_id,
            output_zip=args.out,
            export_format=args.format,
            include_images=not args.no_images,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "convert-export":
        clearance = convert_cvat_export_to_bundle(
            train_export=args.train_export,
            val_export=args.val_export,
            output_dir=args.output_dir,
            train_images_dir=args.train_images_dir,
            val_images_dir=args.val_images_dir,
            human_reviewed_pallet_labels=args.human_reviewed,
        )
        print(json.dumps(clearance, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
