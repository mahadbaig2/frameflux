"""K.1 (Warehouse_027) held-out pilot preparation and CVAT <-> ml6_sequence_v1 roundtrip."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

DEFAULT_REVIEW_PACKET_PATH = Path("ml/datasets/labels/k1_warehouse027_review_packet.json")
DEFAULT_SPLITS_PATH = Path("ml/datasets/manifests/splits.json")
DEFAULT_TAXONOMY_PATH = Path("ml/configs/taxonomy.yaml")
DEFAULT_PILOT_CLASSES: tuple[str, ...] = (
    "forklift",
    "pallet",
    "pallet_truck",
    "person",
    "box",
    "ignore",
)
VALID_VISIBILITIES = frozenset({"visible", "occluded", "ambiguous"})


def compute_file_sha256(path: Path) -> str:
    """Compute hex SHA-256 of a file in streaming 1 MiB chunks."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _compute_geometry_sha256(
    *,
    kind: str,
    points: list[dict[str, float]],
    classes: list[str],
    min_dwell_ms: int,
    confirm_samples: int,
    anchor_policy: str,
    boundary_policy: str,
    enabled: bool,
) -> str:
    try:
        from backend.app.streams.zones import compute_geometry_sha256

        return compute_geometry_sha256(
            kind=kind,
            points=points,
            classes=classes,
            min_dwell_ms=min_dwell_ms,
            confirm_samples=confirm_samples,
            anchor_policy=anchor_policy,
            boundary_policy=boundary_policy,
            enabled=enabled,
        )
    except ImportError:
        payload = {
            "kind": kind,
            "points": points,
            "classes": classes,
            "min_dwell_ms": min_dwell_ms,
            "confirm_samples": confirm_samples,
            "anchor_policy": anchor_policy,
            "boundary_policy": boundary_policy,
            "enabled": enabled,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


def verify_review_packet(
    packet_path: Path = DEFAULT_REVIEW_PACKET_PATH,
    *,
    video_dir: Path | None = None,
    splits_path: Path = DEFAULT_SPLITS_PATH,
) -> dict[str, Any]:
    """Verify Warehouse_027 review packet digests, split independence, and frame lineage."""
    from benchmarks.warehouse_eval import load_split_manifest
    from scripts.warehouse.validate_k1_heldout_inputs import (
        CT25_AUGMENTATION_PAIRS,
        DISALLOWED_FACILITY_TOKENS,
        DISALLOWED_HELDOUT_GROUPS,
        WAREHOUSE_026_SHA256_PREFIXES,
    )

    packet = json.loads(packet_path.read_text(encoding="utf-8"))
    splits = load_split_manifest(splits_path) if splits_path.exists() else {}

    non_test_groups: set[str] = set()
    for s_name, s_info in splits.get("splits", {}).items():
        if s_name != "test":
            non_test_groups.update(s_info.get("recording_groups", []))

    errors: list[str] = []
    sequence_reports: list[dict[str, Any]] = []

    for idx, seq in enumerate(packet.get("sequences", [])):
        fixture_id = str(seq.get("fixture_id") or f"seq-{idx}")
        rec_group = str(seq.get("recording_group") or "")
        split = str(seq.get("split") or "")
        src_sha = str(seq.get("source_sha256") or "").lower()
        upstream_path = str(seq.get("upstream_path") or "")

        if split != "test":
            errors.append(f"{fixture_id}: split={split!r} != 'test'")
        if rec_group in DISALLOWED_HELDOUT_GROUPS or rec_group in non_test_groups:
            errors.append(f"{fixture_id}: recording_group={rec_group!r} overlaps non-test split")
        if any(src_sha.startswith(p) for p in WAREHOUSE_026_SHA256_PREFIXES):
            errors.append(f"{fixture_id}: source_sha256={src_sha} matches Warehouse_026")

        blob = " ".join([fixture_id, rec_group, upstream_path]).lower()
        for tok in DISALLOWED_FACILITY_TOKENS:
            if tok in blob:
                errors.append(f"{fixture_id}: disallowed facility token {tok!r} in metadata")
        for a, b in CT25_AUGMENTATION_PAIRS:
            if a in blob or b in blob:
                errors.append(f"{fixture_id}: CT2.5 twin token ({a}, {b}) in metadata")

        disk_sha: str | None = None
        if video_dir is not None:
            vid_name = Path(upstream_path).name if upstream_path else f"{fixture_id}.mp4"
            vid_path = video_dir / vid_name
            if not vid_path.is_file():
                errors.append(f"{fixture_id}: video file not found at {vid_path}")
            else:
                disk_sha = compute_file_sha256(vid_path)
                if disk_sha != src_sha:
                    errors.append(f"{fixture_id}: disk sha256 {disk_sha} != packet {src_sha}")

        origin_pts_us = seq.get("origin_pts_us")
        frames = seq.get("frames", [])
        prev_idx = -1
        prev_off = -1
        for f in frames:
            f_idx = f.get("frame_index")
            pts_us = f.get("source_pts_us", f.get("pts_us"))
            off_us = f.get("recording_offset_us", f.get("offset_us"))
            if not isinstance(f_idx, int) or f_idx <= prev_idx:
                errors.append(f"{fixture_id}: non-monotonic frame_index {f_idx}")
                break
            if not isinstance(off_us, int) or off_us <= prev_off:
                errors.append(f"{fixture_id}: non-monotonic offset_us {off_us}")
                break
            if isinstance(origin_pts_us, int) and pts_us != origin_pts_us + off_us:
                errors.append(f"{fixture_id}: pts_us {pts_us} != origin {origin_pts_us} + {off_us}")
                break
            prev_idx = f_idx
            prev_off = off_us

        sequence_reports.append(
            {
                "fixture_id": fixture_id,
                "recording_id": seq.get("recording_id"),
                "source_sha256": src_sha,
                "disk_sha256": disk_sha,
                "digest_verified": disk_sha == src_sha if disk_sha is not None else None,
                "frame_count": len(frames),
                "zones_count": len(seq.get("zones", [])),
                "excluded_intervals_count": len(seq.get("excluded_intervals", [])),
            }
        )

    return {
        "valid": len(errors) == 0,
        "review_status": packet.get("review_status"),
        "annotation_revision": packet.get("annotation_revision"),
        "sequence_count": len(sequence_reports),
        "sequences": sequence_reports,
        "errors": errors,
    }


def _default_pilot_zone(zone_id: str = "z-k1-aisle", revision: int = 1) -> dict[str, Any]:
    points = [
        {"x": 0.15, "y": 0.25},
        {"x": 0.65, "y": 0.25},
        {"x": 0.65, "y": 0.85},
        {"x": 0.15, "y": 0.85},
    ]
    gsha = _compute_geometry_sha256(
        kind="aisle",
        points=points,
        classes=["forklift", "pallet", "pallet_truck", "person"],
        min_dwell_ms=200,
        confirm_samples=2,
        anchor_policy="bottom_center",
        boundary_policy="inclusive",
        enabled=True,
    )
    return {
        "zone_id": zone_id,
        "name": "Warehouse 027 Pilot Aisle Zone",
        "kind": "aisle",
        "revision": revision,
        "geometry_sha256": gsha,
        "points": points,
        "classes": ["forklift", "pallet", "pallet_truck", "person"],
        "min_dwell_ms": 200,
        "confirm_samples": 2,
        "anchor_policy": "bottom_center",
        "boundary_policy": "inclusive",
        "enabled": True,
    }


def _select_pilot_indices(total_frames: int, frames_per_sequence: int) -> list[int]:
    if total_frames <= 0 or frames_per_sequence <= 0:
        return []
    step = max(1, total_frames // frames_per_sequence)
    return list(range(0, total_frames, step))[:frames_per_sequence]


def _extract_sequence_frames(
    seq: dict[str, Any],
    frame_indices_needed: dict[int, Path],
    video_dir: Path,
) -> None:
    import cv2

    vid_name = Path(seq.get("upstream_path") or "").name
    vid_path = video_dir / vid_name
    cap = cv2.VideoCapture(str(vid_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video {vid_path}")
    try:
        for target_idx, out_img in sorted(frame_indices_needed.items()):
            cap.set(cv2.CAP_PROP_POS_FRAMES, target_idx)
            ok, frame_bgr = cap.read()
            if not ok:
                raise RuntimeError(f"Failed to read frame {target_idx} from {vid_path}")
            out_img.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(out_img), frame_bgr)
    finally:
        cap.release()


def _build_lineage_manifest_from_slices(
    packet_path: Path,
    seq_slices: list[tuple[dict[str, Any], list[dict[str, Any]]]],
    *,
    video_dir: Path | None = None,
    extract_dir: Path | None = None,
    include_default_excluded: bool = True,
    batch_index: int | None = None,
    batch_count: int | None = None,
) -> dict[str, Any]:
    pilot_sequences: list[dict[str, Any]] = []
    cvat_frames: list[dict[str, Any]] = []
    cvat_frame_counter = 0

    for seq, selected in seq_slices:
        if not selected:
            continue

        zones = list(seq.get("zones") or [])
        if not zones:
            zones = [_default_pilot_zone(zone_id=f"z-{seq['fixture_id'][-11:]}-aisle", revision=1)]

        excluded = list(seq.get("excluded_intervals") or [])
        if include_default_excluded and not excluded and len(selected) >= 3:
            # Reserve the penultimate pilot frame window as an explicit excluded interval example
            excl_off = int(selected[-2].get("recording_offset_us", selected[-2]["offset_us"]))
            excluded = [
                {
                    "start_offset_us": max(0, excl_off - 50_000),
                    "end_offset_us": excl_off + 50_000,
                    "reason": "ambiguous_occlusion",
                }
            ]

        origin_pts_us = int(seq.get("origin_pts_us", 0))
        pilot_seq_frames: list[dict[str, Any]] = []
        frame_indices_needed: dict[int, Path] = {}

        for f in selected:
            f_idx = int(f["frame_index"])
            off_us = int(f.get("recording_offset_us", f["offset_us"]))
            src_pts_us = int(f.get("source_pts_us", f.get("pts_us", origin_pts_us + off_us)))
            cap_at = str(f.get("capture_at") or f.get("capture_at_utc"))
            rel_img = f"{seq['fixture_id']}__frame_{f_idx:06d}.jpg"

            pilot_frame = {
                "cvat_frame_index": cvat_frame_counter,
                "cvat_image_name": rel_img,
                "frame_index": f_idx,
                "source_pts_us": src_pts_us,
                "recording_offset_us": off_us,
                "capture_at": cap_at,
            }
            pilot_seq_frames.append(pilot_frame)
            cvat_frames.append(
                {
                    "cvat_frame_index": cvat_frame_counter,
                    "cvat_image_name": rel_img,
                    "recording_id": seq["recording_id"],
                    "fixture_id": seq["fixture_id"],
                    **pilot_frame,
                }
            )
            if extract_dir is not None:
                frame_indices_needed[f_idx] = extract_dir / rel_img
            cvat_frame_counter += 1

        if video_dir is not None and extract_dir is not None and frame_indices_needed:
            _extract_sequence_frames(seq, frame_indices_needed, video_dir)

        pilot_sequences.append(
            {
                "schema_version": 1,
                "fixture_id": seq["fixture_id"],
                "split": seq["split"],
                "recording_group": seq["recording_group"],
                "source_id": seq["source_id"],
                "recording_id": seq["recording_id"],
                "epoch_id": seq["epoch_id"],
                "source_sha256": seq["source_sha256"],
                "upstream_path": seq.get("upstream_path"),
                "clock_quality": seq["clock_quality"],
                "capture_start_utc": seq["capture_start_utc"],
                "origin_pts_us": origin_pts_us,
                "duration_us": seq["duration_us"],
                "fps": seq["fps"],
                "width": seq["width"],
                "height": seq["height"],
                "zones": zones,
                "excluded_intervals": excluded,
                "frames": pilot_seq_frames,
            }
        )

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "contract": "k1_cvat_pilot_lineage_v1",
        "source_packet": packet_path.as_posix(),
        "total_pilot_frames": cvat_frame_counter,
        "labels": list(DEFAULT_PILOT_CLASSES),
        "sequences": pilot_sequences,
        "cvat_frames": cvat_frames,
    }
    if batch_index is not None:
        manifest["batch_index"] = batch_index
    if batch_count is not None:
        manifest["batch_count"] = batch_count
    return manifest


def prepare_pilot_manifest(
    packet_path: Path = DEFAULT_REVIEW_PACKET_PATH,
    *,
    frames_per_sequence: int = 12,
    video_dir: Path | None = None,
    extract_dir: Path | None = None,
) -> dict[str, Any]:
    """Select a deterministic ~24-frame pilot from Warehouse_027 and preserve full lineage."""
    packet = json.loads(packet_path.read_text(encoding="utf-8"))
    seq_slices: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for seq in packet.get("sequences", []):
        frames = seq.get("frames", [])
        if not frames:
            continue
        indices = _select_pilot_indices(len(frames), frames_per_sequence)
        seq_slices.append((seq, [frames[i] for i in indices]))

    return _build_lineage_manifest_from_slices(
        packet_path,
        seq_slices,
        video_dir=video_dir,
        extract_dir=extract_dir,
        include_default_excluded=True,
    )


def prepare_packet_batches(
    packet_path: Path = DEFAULT_REVIEW_PACKET_PATH,
    *,
    frames_per_sequence_per_batch: int = 12,
    exclude_pilot_frames: bool = True,
    pilot_frames_per_sequence: int = 12,
    max_batches: int | None = None,
    video_dir: Path | None = None,
    extract_dir: Path | None = None,
) -> dict[str, Any]:
    """Partition the full Warehouse_027 packet into bounded, non-overlapping review batches."""
    if frames_per_sequence_per_batch <= 0:
        raise ValueError("frames_per_sequence_per_batch must be >= 1")
    packet = json.loads(packet_path.read_text(encoding="utf-8"))

    remaining_by_seq: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    max_len = 0
    for seq in packet.get("sequences", []):
        frames = seq.get("frames", [])
        if not frames:
            continue
        if exclude_pilot_frames:
            pilot_indices = set(_select_pilot_indices(len(frames), pilot_frames_per_sequence))
            pool = [f for idx, f in enumerate(frames) if idx not in pilot_indices]
        else:
            pool = list(frames)
        remaining_by_seq.append((seq, pool))
        max_len = max(max_len, len(pool))

    total_batches = (max_len + frames_per_sequence_per_batch - 1) // frames_per_sequence_per_batch if max_len else 0
    if max_batches is not None:
        if max_batches <= 0:
            raise ValueError("max_batches must be >= 1")
        total_batches = min(total_batches, max_batches)

    batches: list[dict[str, Any]] = []
    for b_idx in range(total_batches):
        start = b_idx * frames_per_sequence_per_batch
        end = start + frames_per_sequence_per_batch
        seq_slices = [(seq, pool[start:end]) for seq, pool in remaining_by_seq if pool[start:end]]
        batch_extract_dir = (extract_dir / f"batch_{b_idx + 1:03d}") if extract_dir is not None else None
        batches.append(
            _build_lineage_manifest_from_slices(
                packet_path,
                seq_slices,
                video_dir=video_dir,
                extract_dir=batch_extract_dir,
                include_default_excluded=False,
                batch_index=b_idx + 1,
                batch_count=total_batches,
            )
        )

    return {
        "schema_version": 1,
        "contract": "k1_cvat_batch_plan_v1",
        "source_packet": packet_path.as_posix(),
        "exclude_pilot_frames": exclude_pilot_frames,
        "frames_per_sequence_per_batch": frames_per_sequence_per_batch,
        "batch_count": len(batches),
        "total_frames": sum(b["total_pilot_frames"] for b in batches),
        "batches": batches,
    }


def merge_ml6_batches(
    batch_manifests: list[dict[str, Any]],
    *,
    annotation_revision: str = "human-review-ml3-v1",
    reviewed: bool | None = None,
) -> dict[str, Any]:
    """Merge mapped ml6_sequence_v1 batch manifests into one deduplicated packet."""
    if not batch_manifests:
        raise ValueError("At least one ml6_sequence_v1 batch manifest is required")

    all_reviewed = all(bool(m.get("reviewed")) for m in batch_manifests) if reviewed is None else reviewed
    merged_by_rec: dict[str, dict[str, Any]] = {}
    frames_by_rec: dict[str, dict[int, dict[str, Any]]] = {}
    events_by_rec: dict[str, list[dict[str, Any]]] = {}

    for manifest in batch_manifests:
        for seq in manifest.get("sequences", []):
            rec_id = str(seq["recording_id"])
            if rec_id not in merged_by_rec:
                seq_copy = {k: v for k, v in seq.items() if k not in {"frames", "events"}}
                seq_copy["annotation_revision"] = annotation_revision
                merged_by_rec[rec_id] = seq_copy
                frames_by_rec[rec_id] = {}
                events_by_rec[rec_id] = []
            for frame in seq.get("frames", []):
                f_idx = int(frame["frame_index"])
                existing = frames_by_rec[rec_id].get(f_idx)
                if existing is None or (frame.get("annotations") and not existing.get("annotations")):
                    frames_by_rec[rec_id][f_idx] = frame
            events_by_rec[rec_id].extend(seq.get("events", []))

    merged_sequences: list[dict[str, Any]] = []
    for rec_id, seq_base in merged_by_rec.items():
        sorted_frames = [frames_by_rec[rec_id][k] for k in sorted(frames_by_rec[rec_id])]
        sorted_events = sorted(
            events_by_rec[rec_id],
            key=lambda e: (int(e.get("recording_offset_us", 0)), str(e.get("event_id", ""))),
        )
        for ev_idx, ev in enumerate(sorted_events):
            ev["event_id"] = f"ev-k1-{ev_idx + 1}"
        seq_out = dict(seq_base)
        seq_out["frames"] = sorted_frames
        seq_out["events"] = sorted_events
        merged_sequences.append(seq_out)

    return {
        "schema_version": 1,
        "contract": "ml6_sequence_v1",
        "annotation_revision": annotation_revision,
        "reviewed": all_reviewed,
        "review_status": "reviewed" if all_reviewed else "pending_human_review",
        "taxonomy_ref": "ml/configs/taxonomy.yaml",
        "sequences": merged_sequences,
    }


def _is_excluded(offset_us: int, excluded_intervals: list[dict[str, Any]]) -> bool:
    for iv in excluded_intervals:
        if int(iv["start_offset_us"]) <= offset_us < int(iv["end_offset_us"]):
            return True
    return False


def _normalize_bbox(
    xtl: float, ytl: float, xbr: float, ybr: float, width: int, height: int
) -> list[float]:
    x1 = max(0.0, min(1.0, xtl / width))
    y1 = max(0.0, min(1.0, ytl / height))
    x2 = max(0.0, min(1.0, xbr / width))
    y2 = max(0.0, min(1.0, ybr / height))
    return [round(x1, 6), round(y1, 6), round(x2, 6), round(y2, 6)]


def _parse_cvat_xml(
    xml_path: Path,
    pilot_manifest: dict[str, Any],
) -> tuple[dict[tuple[str, int], list[dict[str, Any]]], list[dict[str, Any]]]:
    """Parse CVAT for Video 1.1 or CVAT for Images 1.1 XML into per-frame annotations and zone events."""
    tree = ET.parse(xml_path)
    root = tree.getroot()

    by_cvat_idx: dict[int, dict[str, Any]] = {
        int(item["cvat_frame_index"]): item for item in pilot_manifest["cvat_frames"]
    }
    by_img_name: dict[str, dict[str, Any]] = {
        str(item["cvat_image_name"]): item for item in pilot_manifest["cvat_frames"]
    }
    seq_by_rec: dict[str, dict[str, Any]] = {
        str(s["recording_id"]): s for s in pilot_manifest["sequences"]
    }

    per_frame_anns: dict[tuple[str, int], list[dict[str, Any]]] = {}
    raw_events: list[dict[str, Any]] = []

    def _handle_box(
        frame_info: dict[str, Any],
        *,
        label: str,
        track_id: str,
        xtl: float,
        ytl: float,
        xbr: float,
        ybr: float,
        occluded: bool,
        attrs: dict[str, str],
        is_keyframe: bool = True,
    ) -> None:
        rec_id = str(frame_info["recording_id"])
        f_idx = int(frame_info["frame_index"])
        seq = seq_by_rec[rec_id]
        vis = attrs.get("visibility", "occluded" if occluded else "visible").lower()
        if vis not in VALID_VISIBILITIES:
            vis = "ambiguous"
        per_frame_anns.setdefault((rec_id, f_idx), []).append(
            {
                "track_id": track_id,
                "label": label,
                "bbox_xyxy": _normalize_bbox(xtl, ytl, xbr, ybr, int(seq["width"]), int(seq["height"])),
                "visibility": vis,
            }
        )
        zone_event = attrs.get("zone_event", "none")
        if zone_event and zone_event != "none" and is_keyframe:
            seq_zone_ids = {str(z["zone_id"]) for z in seq.get("zones", [])}
            zone_id = attrs.get("zone_id") or (seq["zones"][0]["zone_id"] if seq["zones"] else "z-default")
            if seq_zone_ids and zone_id not in seq_zone_ids:
                return
            geom_rev = int(
                attrs.get("geometry_revision")
                or (seq["zones"][0]["revision"] if seq["zones"] else 1)
            )
            raw_events.append(
                {
                    "recording_id": rec_id,
                    "event_type": zone_event,
                    "track_id": track_id,
                    "object_class": label,
                    "zone_id": zone_id,
                    "geometry_revision": geom_rev,
                    "source_pts_us": int(frame_info["source_pts_us"]),
                    "recording_offset_us": int(frame_info["recording_offset_us"]),
                    "capture_at": str(frame_info["capture_at"]),
                    "tolerance_us": 1_000_000,
                    "initial_occupancy": False,
                }
            )

    # Track-based CVAT XML (<track id="..." label="..."><box frame="..." .../></track>)
    for track_el in root.findall(".//track"):
        track_id = f"cvat-track-{track_el.attrib.get('id', '0')}"
        label = str(track_el.attrib.get("label", "ignore"))
        for box_el in track_el.findall("box"):
            if box_el.attrib.get("outside") == "1":
                continue
            cvat_idx = int(box_el.attrib["frame"])
            frame_info = by_cvat_idx.get(cvat_idx)
            if frame_info is None:
                continue
            attrs = {
                a.attrib["name"]: (a.text or "").strip()
                for a in box_el.findall("attribute")
                if "name" in a.attrib
            }
            eff_track_id = attrs.get("track_id") or track_id
            _handle_box(
                frame_info,
                label=label,
                track_id=eff_track_id,
                xtl=float(box_el.attrib["xtl"]),
                ytl=float(box_el.attrib["ytl"]),
                xbr=float(box_el.attrib["xbr"]),
                ybr=float(box_el.attrib["ybr"]),
                occluded=box_el.attrib.get("occluded") == "1",
                attrs=attrs,
                is_keyframe=box_el.attrib.get("keyframe", "1") == "1",
            )

    # Image-based CVAT XML (<image id="..." name="..."><box label="..." .../></image>)
    for img_el in root.findall(".//image"):
        img_name = img_el.attrib.get("name", "")
        cvat_idx = int(img_el.attrib["id"]) if "id" in img_el.attrib else -1
        frame_info = by_img_name.get(img_name) or by_cvat_idx.get(cvat_idx)
        if frame_info is None:
            continue
        for b_idx, box_el in enumerate(img_el.findall("box")):
            attrs = {
                a.attrib["name"]: (a.text or "").strip()
                for a in box_el.findall("attribute")
                if "name" in a.attrib
            }
            eff_track_id = attrs.get("track_id") or f"cvat-img-{cvat_idx}-{b_idx}"
            _handle_box(
                frame_info,
                label=str(box_el.attrib.get("label", "ignore")),
                track_id=eff_track_id,
                xtl=float(box_el.attrib["xtl"]),
                ytl=float(box_el.attrib["ytl"]),
                xbr=float(box_el.attrib["xbr"]),
                ybr=float(box_el.attrib["ybr"]),
                occluded=box_el.attrib.get("occluded") == "1",
                attrs=attrs,
                is_keyframe=box_el.attrib.get("keyframe", "1") == "1",
            )

    return per_frame_anns, raw_events


def _parse_coco_json(
    coco_path: Path,
    pilot_manifest: dict[str, Any],
) -> tuple[dict[tuple[str, int], list[dict[str, Any]]], list[dict[str, Any]]]:
    """Parse COCO 1.0 JSON export into per-frame annotations and zone events."""
    payload = json.loads(coco_path.read_text(encoding="utf-8"))
    cat_by_id = {int(c["id"]): str(c["name"]) for c in payload.get("categories", [])}
    by_img_name = {str(item["cvat_image_name"]): item for item in pilot_manifest["cvat_frames"]}
    by_cvat_idx = {int(item["cvat_frame_index"]): item for item in pilot_manifest["cvat_frames"]}
    seq_by_rec = {str(s["recording_id"]): s for s in pilot_manifest["sequences"]}

    img_id_to_frame: dict[int, dict[str, Any]] = {}
    for img in payload.get("images", []):
        img_id = int(img["id"])
        name = str(img.get("file_name", ""))
        frame_info = by_img_name.get(name) or by_cvat_idx.get(img_id - 1)
        if frame_info is not None:
            img_id_to_frame[img_id] = frame_info

    per_frame_anns: dict[tuple[str, int], list[dict[str, Any]]] = {}
    raw_events: list[dict[str, Any]] = []

    for a_idx, ann in enumerate(payload.get("annotations", [])):
        frame_info = img_id_to_frame.get(int(ann["image_id"]))
        if frame_info is None:
            continue
        rec_id = str(frame_info["recording_id"])
        f_idx = int(frame_info["frame_index"])
        seq = seq_by_rec[rec_id]
        x, y, w, h = (float(v) for v in ann["bbox"])
        attrs = ann.get("attributes") or {}
        track_id = str(attrs.get("track_id") or ann.get("track_id") or f"coco-track-{a_idx}")
        vis = str(attrs.get("visibility") or ("occluded" if attrs.get("occluded") else "visible")).lower()
        if vis not in VALID_VISIBILITIES:
            vis = "ambiguous"
        label = cat_by_id.get(int(ann["category_id"]), "ignore")

        per_frame_anns.setdefault((rec_id, f_idx), []).append(
            {
                "track_id": track_id,
                "label": label,
                "bbox_xyxy": _normalize_bbox(x, y, x + w, y + h, int(seq["width"]), int(seq["height"])),
                "visibility": vis,
            }
        )
        zone_event = str(attrs.get("zone_event") or "none")
        if zone_event and zone_event != "none":
            zone_id = str(attrs.get("zone_id") or (seq["zones"][0]["zone_id"] if seq["zones"] else "z-default"))
            geom_rev = int(attrs.get("geometry_revision") or (seq["zones"][0]["revision"] if seq["zones"] else 1))
            raw_events.append(
                {
                    "recording_id": rec_id,
                    "event_type": zone_event,
                    "track_id": track_id,
                    "object_class": label,
                    "zone_id": zone_id,
                    "geometry_revision": geom_rev,
                    "source_pts_us": int(frame_info["source_pts_us"]),
                    "recording_offset_us": int(frame_info["recording_offset_us"]),
                    "capture_at": str(frame_info["capture_at"]),
                    "tolerance_us": 1_000_000,
                    "initial_occupancy": False,
                }
            )

    return per_frame_anns, raw_events


def map_cvat_export_to_ml6(
    export_path: Path,
    pilot_manifest: dict[str, Any],
    *,
    annotation_revision: str = "human-review-ml3-v1@pilot",
    reviewed: bool = False,
) -> dict[str, Any]:
    """Map exported CVAT XML or COCO JSON back into ml6_sequence_v1 preserving full lineage."""
    if export_path.suffix.lower() == ".xml":
        per_frame_anns, raw_events = _parse_cvat_xml(export_path, pilot_manifest)
    else:
        per_frame_anns, raw_events = _parse_coco_json(export_path, pilot_manifest)

    events_by_rec: dict[str, list[dict[str, Any]]] = {}
    for ev_idx, ev in enumerate(raw_events):
        rec_id = str(ev["recording_id"])
        ev_copy = {k: v for k, v in ev.items() if k != "recording_id"}
        ev_copy["event_id"] = f"ev-k1-{ev_idx + 1}"
        events_by_rec.setdefault(rec_id, []).append(ev_copy)

    ml6_sequences: list[dict[str, Any]] = []
    for seq in pilot_manifest["sequences"]:
        rec_id = str(seq["recording_id"])
        excluded = seq.get("excluded_intervals", [])
        ml6_frames: list[dict[str, Any]] = []
        for f in seq["frames"]:
            f_idx = int(f["frame_index"])
            off_us = int(f["recording_offset_us"])
            excluded_flag = _is_excluded(off_us, excluded)
            anns = [] if excluded_flag else per_frame_anns.get((rec_id, f_idx), [])
            cov = "excluded" if excluded_flag else ("covered" if reviewed or anns else "gap")
            ml6_frames.append(
                {
                    "frame_index": f_idx,
                    "source_pts_us": int(f["source_pts_us"]),
                    "recording_offset_us": off_us,
                    "capture_at": str(f["capture_at"]),
                    "coverage_state": cov,
                    "annotations": anns,
                }
            )

        ml6_sequences.append(
            {
                "schema_version": 1,
                "annotation_revision": annotation_revision,
                "split": seq["split"],
                "recording_group": seq["recording_group"],
                "source_id": seq["source_id"],
                "recording_id": rec_id,
                "epoch_id": seq["epoch_id"],
                "source_sha256": seq["source_sha256"],
                "upstream_path": seq.get("upstream_path"),
                "clock_quality": seq["clock_quality"],
                "capture_start_utc": seq["capture_start_utc"],
                "origin_pts_us": int(seq["origin_pts_us"]),
                "duration_us": int(seq["duration_us"]),
                "fps": float(seq["fps"]),
                "width": int(seq["width"]),
                "height": int(seq["height"]),
                "zones": seq["zones"],
                "excluded_intervals": excluded,
                "frames": ml6_frames,
                "events": events_by_rec.get(rec_id, []),
            }
        )

    return {
        "schema_version": 1,
        "contract": "ml6_sequence_v1",
        "annotation_revision": annotation_revision,
        "reviewed": reviewed,
        "review_status": "reviewed" if reviewed else "pending_human_review",
        "taxonomy_ref": "ml/configs/taxonomy.yaml",
        "sequences": ml6_sequences,
    }


def create_cvat_pilot_task(
    pilot_manifest: dict[str, Any],
    frames_dir: Path,
    *,
    task_name: str = "k1_warehouse027_heldout_pilot",
    cvat_host: str | None = None,
    cvat_username: str | None = None,
    cvat_password: str | None = None,
) -> dict[str, Any]:
    """Create a dedicated Warehouse_027 held-out task on a live CVAT instance."""
    from cvat_sdk import make_client  # type: ignore[import-not-found]
    from cvat_sdk.core.proxies.tasks import ResourceType  # type: ignore[import-not-found]

    host = cvat_host or os.environ.get("CVAT_HOST")
    if not host:
        raise RuntimeError("CVAT_HOST is required to create a live CVAT task")
    user = cvat_username or os.environ.get("CVAT_USERNAME")
    password = cvat_password or os.environ.get("CVAT_PASSWORD")
    creds = (user, password) if user and password else None

    resources = [str(frames_dir / item["cvat_image_name"]) for item in pilot_manifest["cvat_frames"]]
    for res in resources:
        if not Path(res).is_file():
            raise FileNotFoundError(f"Missing extracted pilot frame: {res}")

    common_attrs = [
        {"name": "track_id", "mutable": True, "input_type": "text", "values": [""]},
        {
            "name": "visibility",
            "mutable": True,
            "input_type": "select",
            "values": ["visible", "occluded", "ambiguous"],
        },
        {
            "name": "zone_event",
            "mutable": True,
            "input_type": "select",
            "values": ["none", "object_entered_zone", "object_exited_zone", "object_crossed_line"],
        },
        {"name": "zone_id", "mutable": True, "input_type": "text", "values": [""]},
        {"name": "geometry_revision", "mutable": True, "input_type": "number", "values": ["1", "100", "1"]},
    ]
    labels = [{"name": name, "attributes": common_attrs} for name in pilot_manifest["labels"]]

    with make_client(host=host, credentials=creds) as client:
        task = client.tasks.create_from_data(
            spec={"name": task_name, "labels": labels},
            resource_type=ResourceType.LOCAL,
            resources=resources,
            data_params={"image_quality": 75},
        )
        task_url = f"{host.rstrip('/')}/tasks/{task.id}"
        jobs = task.get_jobs()
        job_id = jobs[0].id if jobs else None
        job_url = f"{task_url}/jobs/{job_id}" if job_id is not None else None
        return {
            "task_id": task.id,
            "task_name": task_name,
            "task_url": task_url,
            "job_id": job_id,
            "job_url": job_url,
            "frame_count": len(resources),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_verify = sub.add_parser("verify-packet", help="Verify Warehouse_027 review packet digests & independence")
    p_verify.add_argument("--packet", type=Path, default=DEFAULT_REVIEW_PACKET_PATH)
    p_verify.add_argument("--video-dir", type=Path, default=None)
    p_verify.add_argument("--splits", type=Path, default=DEFAULT_SPLITS_PATH)

    p_prep = sub.add_parser("prepare-pilot", help="Create pilot lineage manifest and optionally extract frames")
    p_prep.add_argument("--packet", type=Path, default=DEFAULT_REVIEW_PACKET_PATH)
    p_prep.add_argument("--frames-per-seq", type=int, default=12)
    p_prep.add_argument("--video-dir", type=Path, default=None)
    p_prep.add_argument("--extract-dir", type=Path, default=None)
    p_prep.add_argument("--out", type=Path, required=True)
    p_prep.add_argument("--create-cvat-task", action="store_true")
    p_prep.add_argument("--task-name", default="k1_warehouse027_heldout_pilot")

    p_map = sub.add_parser("map-export", help="Map CVAT XML/COCO export into ml6_sequence_v1 and validate")
    p_map.add_argument("--export", type=Path, required=True)
    p_map.add_argument("--pilot-manifest", type=Path, required=True)
    p_map.add_argument("--out", type=Path, required=True)
    p_map.add_argument("--annotation-revision", default="human-review-ml3-v1@pilot")
    p_map.add_argument("--reviewed", action="store_true")
    p_map.add_argument("--splits", type=Path, default=DEFAULT_SPLITS_PATH)
    p_map.add_argument("--taxonomy", type=Path, default=DEFAULT_TAXONOMY_PATH)

    p_batches = sub.add_parser(
        "prepare-batches",
        help="Partition Warehouse_027 review packet into bounded reviewable CVAT batches",
    )
    p_batches.add_argument("--packet", type=Path, default=DEFAULT_REVIEW_PACKET_PATH)
    p_batches.add_argument("--frames-per-seq-per-batch", type=int, default=12)
    p_batches.add_argument("--include-pilot-frames", action="store_true")
    p_batches.add_argument("--pilot-frames-per-seq", type=int, default=12)
    p_batches.add_argument("--max-batches", type=int, default=None)
    p_batches.add_argument("--video-dir", type=Path, default=None)
    p_batches.add_argument("--extract-dir", type=Path, default=None)
    p_batches.add_argument("--out-dir", type=Path, required=True)

    p_merge = sub.add_parser("merge-batches", help="Merge mapped ml6_sequence_v1 batch files and validate")
    p_merge.add_argument("--inputs", type=Path, nargs="+", required=True)
    p_merge.add_argument("--out", type=Path, required=True)
    p_merge.add_argument("--annotation-revision", default="human-review-ml3-v1")
    p_merge.add_argument("--reviewed", action="store_true")
    p_merge.add_argument("--splits", type=Path, default=DEFAULT_SPLITS_PATH)
    p_merge.add_argument("--taxonomy", type=Path, default=DEFAULT_TAXONOMY_PATH)

    args = parser.parse_args()

    if args.command == "verify-packet":
        rep = verify_review_packet(args.packet, video_dir=args.video_dir, splits_path=args.splits)
        print(json.dumps(rep, indent=2))
        return 0 if rep["valid"] else 1

    if args.command == "prepare-pilot":
        pilot = prepare_pilot_manifest(
            args.packet,
            frames_per_sequence=args.frames_per_seq,
            video_dir=args.video_dir,
            extract_dir=args.extract_dir,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(pilot, indent=2), encoding="utf-8")
        result: dict[str, Any] = {"pilot_manifest": str(args.out), "total_pilot_frames": pilot["total_pilot_frames"]}
        if args.create_cvat_task:
            if args.extract_dir is None:
                raise SystemExit("--extract-dir is required with --create-cvat-task")
            result["cvat_task"] = create_cvat_pilot_task(pilot, args.extract_dir, task_name=args.task_name)
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "map-export":
        pilot = json.loads(args.pilot_manifest.read_text(encoding="utf-8"))
        ml6 = map_cvat_export_to_ml6(
            args.export,
            pilot,
            annotation_revision=args.annotation_revision,
            reviewed=args.reviewed,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(ml6, indent=2), encoding="utf-8")
        from benchmarks.warehouse_eval import load_canonical_labels, load_split_manifest
        from scripts.warehouse.validate_k1_heldout_inputs import validate_k1_heldout_manifest

        allowed = load_canonical_labels(args.taxonomy) if args.taxonomy.exists() else None
        splits = load_split_manifest(args.splits) if args.splits.exists() else None
        val_report = validate_k1_heldout_manifest(ml6, allowed_labels=allowed, splits_manifest=splits)
        print(json.dumps({"output": str(args.out), "validation": val_report}, indent=2))
        return 0 if val_report["valid"] else 1

    if args.command == "prepare-batches":
        plan = prepare_packet_batches(
            args.packet,
            frames_per_sequence_per_batch=args.frames_per_seq_per_batch,
            exclude_pilot_frames=not args.include_pilot_frames,
            pilot_frames_per_sequence=args.pilot_frames_per_seq,
            max_batches=args.max_batches,
            video_dir=args.video_dir,
            extract_dir=args.extract_dir,
        )
        args.out_dir.mkdir(parents=True, exist_ok=True)
        batch_files: list[str] = []
        for batch in plan["batches"]:
            b_path = args.out_dir / f"batch_{batch['batch_index']:03d}.json"
            b_path.write_text(json.dumps(batch, indent=2), encoding="utf-8")
            batch_files.append(str(b_path))
        plan_summary = {
            "schema_version": plan["schema_version"],
            "contract": plan["contract"],
            "source_packet": plan["source_packet"],
            "exclude_pilot_frames": plan["exclude_pilot_frames"],
            "frames_per_sequence_per_batch": plan["frames_per_sequence_per_batch"],
            "batch_count": plan["batch_count"],
            "total_frames": plan["total_frames"],
            "batch_files": batch_files,
        }
        (args.out_dir / "batch_plan.json").write_text(json.dumps(plan_summary, indent=2), encoding="utf-8")
        print(json.dumps(plan_summary, indent=2))
        return 0

    if args.command == "merge-batches":
        loaded = [json.loads(p.read_text(encoding="utf-8")) for p in args.inputs]
        merged = merge_ml6_batches(
            loaded,
            annotation_revision=args.annotation_revision,
            reviewed=True if args.reviewed else None,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(merged, indent=2), encoding="utf-8")
        from benchmarks.warehouse_eval import load_canonical_labels, load_split_manifest
        from scripts.warehouse.validate_k1_heldout_inputs import validate_k1_heldout_manifest

        allowed = load_canonical_labels(args.taxonomy) if args.taxonomy.exists() else None
        splits = load_split_manifest(args.splits) if args.splits.exists() else None
        val_report = validate_k1_heldout_manifest(merged, allowed_labels=allowed, splits_manifest=splits)
        print(json.dumps({"output": str(args.out), "validation": val_report}, indent=2))
        return 0 if val_report["valid"] else 1

    return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
