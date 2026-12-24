"""Reproducible warehouse tracking evaluation against independent reference annotations."""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import yaml
from scipy.optimize import linear_sum_assignment

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from vision.engine import VisionEngine  # noqa: E402
from vision.processing import FrameInput  # noqa: E402
from vision.tracking import TrackerConfig  # noqa: E402

TIME_MATCH_TOLERANCE_S = 0.12
DEFAULT_TAXONOMY_PATH = Path("ml/configs/taxonomy.yaml")
DEFAULT_SPLITS_PATH = Path("ml/datasets/manifests/splits.json")
VALID_SPLITS = frozenset({"dev", "dev_crop", "val", "test", "synthetic_mechanics"})
VALID_CLOCK_QUALITIES = frozenset(
    {"declared_file_origin", "synchronized_camera", "synthetic_replay", "receiver_estimate"}
)
VALID_COVERAGE_STATES = frozenset({"covered", "gap", "excluded"})
ZONE_CROSSING_EVENT_TYPES = frozenset(
    {"object_entered_zone", "object_exited_zone", "object_crossed_line"}
)
DEFAULT_EVENT_TOLERANCE_US = 1_000_000
HOTA_ALPHAS = tuple(round(0.05 * i, 2) for i in range(1, 20))


def _iou(a: list[float], b: list[float]) -> float:
    x1 = max(a[0], b[0])
    y1 = max(a[1], b[1])
    x2 = min(a[2], b[2])
    y2 = min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    return inter / max(1e-9, area_a + area_b - inter)


def count_adjacent_transitions(seq: list[str]) -> int:
    """Count adjacent label or track-ID transitions (e.g. A -> B -> A = 2)."""
    if len(seq) < 2:
        return 0
    return sum(1 for a, b in itertools.pairwise(seq) if a != b)


def match_frame_bipartite(
    gt_objects: list[dict],
    pred_objects: list[dict],
    iou_threshold: float = 0.25,
) -> tuple[dict[int, tuple[int, float]], list[int]]:
    """Deterministic one-to-one bipartite matching maximizing match count then total IoU.

    Returns (gt_idx -> (pred_idx, iou), unmatched_pred_indices).
    """
    m = len(gt_objects)
    n = len(pred_objects)
    if m == 0:
        return {}, list(range(n))
    if n == 0:
        return {}, []

    # Padded cost matrix: columns 0..n-1 are predictions, n..n+m-1 are unmatched slots.
    # Valid match has cost -1000 - iou (maximizes matches first, then IoU).
    cost = np.full((m, n + m), 1e6, dtype=np.float64)
    ious = np.zeros((m, n), dtype=np.float64)
    for i, gt in enumerate(gt_objects):
        cost[i, n + i] = 0.0
        for j, pred in enumerate(pred_objects):
            score = _iou(gt["xyxy"], pred["xyxy"])
            ious[i, j] = score
            if score >= iou_threshold:
                cost[i, j] = -1000.0 - score

    row_ind, col_ind = linear_sum_assignment(cost)
    matches: dict[int, tuple[int, float]] = {}
    matched_preds: set[int] = set()
    for r, c in zip(row_ind, col_ind, strict=False):
        if c < n and ious[r, c] >= iou_threshold:
            matches[int(r)] = (int(c), float(ious[r, c]))
            matched_preds.add(int(c))

    unmatched_preds = [j for j in range(n) if j not in matched_preds]
    return matches, unmatched_preds


def _verify_file_sha256(path: Path, expected_sha256: str) -> None:
    if len(expected_sha256) != 64:
        return
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if digest != expected_sha256:
        raise RuntimeError(f"SHA-256 mismatch for {path}: expected {expected_sha256}, got {digest}")


def replay_recording(
    video_path: Path,
    model_id: str,
    threshold: float,
    class_smoothing: bool = True,
) -> dict:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS)
    tcfg = TrackerConfig(class_smoothing=class_smoothing)
    engine = VisionEngine.from_model_id(
        model_id,
        display_threshold=threshold,
        tracker_config=tcfg,
    )
    frames = []
    due = 0.0
    idx = 0
    start = perf_counter()
    try:
        while cap.grab():
            if idx / fps + 1e-6 >= due:
                ok, bgr = cap.retrieve()
                if not ok:
                    break
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                frame = FrameInput(
                    rgb=rgb,
                    width=rgb.shape[1],
                    height=rgb.shape[0],
                    frame_id=idx,
                    source_us=round(idx * 1e6 / fps),
                    session_id=engine.session_id,
                    stream_id=engine.stream_id,
                )
                pred = engine.process_frame(frame).prediction
                frames.append(
                    {
                        "frame_index": idx,
                        "seconds": idx / fps,
                        "inference_ms": pred.inference_ms,
                        "objects": [o.model_dump(mode="json") for o in pred.objects],
                    }
                )
                due += 0.2
            idx += 1
    finally:
        cap.release()
        engine.close()

    return {
        "sampled": len(frames),
        "elapsed_s": round(perf_counter() - start, 2),
        "p95_ms": round(float(np.percentile([f["inference_ms"] for f in frames], 95)), 2),
        "frames": frames,
    }


def _select_eval_frame(frames: list[dict], ref_frame: dict) -> dict | None:
    ref_idx = ref_frame.get("frame_index")
    if ref_idx is not None:
        exact = next((f for f in frames if f.get("frame_index") == ref_idx), None)
        if exact is not None:
            return exact
    target_s = ref_frame["seconds"]
    if not frames:
        return None
    nearest = min(frames, key=lambda f: abs(f["seconds"] - target_s))
    if abs(nearest["seconds"] - target_s) <= TIME_MATCH_TOLERANCE_S:
        return nearest
    return None


def evaluate_recording(rec_spec: dict, replay: dict, iou_threshold: float = 0.25) -> dict:
    frames = replay["frames"]
    by_gt_obj: dict[str, list[dict]] = defaultdict(list)

    total_refs = 0
    spatial_matches = 0
    correct_class_matches = 0
    unmatched_refs = 0
    unmatched_preds_total = 0
    unmatched_ref_frames = 0

    for ref_frame in rec_spec["frames"]:
        eval_frame = _select_eval_frame(frames, ref_frame)
        gt_objects = ref_frame["objects"]
        total_refs += len(gt_objects)
        if eval_frame is None:
            unmatched_ref_frames += 1
            unmatched_refs += len(gt_objects)
            for gt in gt_objects:
                by_gt_obj[gt["object_id"]].append(
                    {
                        "seconds": ref_frame["seconds"],
                        "gt_label": gt["label"],
                        "visibility": gt["visibility"],
                        "matched": False,
                        "frame_missing": True,
                        "iou": 0.0,
                        "pred_label": None,
                        "pred_track_id": None,
                        "pred_conf": None,
                    }
                )
            continue

        preds = eval_frame["objects"]
        matches, unmatched_preds = match_frame_bipartite(gt_objects, preds, iou_threshold=iou_threshold)
        unmatched_preds_total += len(unmatched_preds)

        for i, gt in enumerate(gt_objects):
            if i in matches:
                pred_idx, best_iou = matches[i]
                best_pred = preds[pred_idx]
                spatial_matches += 1
                if best_pred["label"] == gt["label"]:
                    correct_class_matches += 1
                by_gt_obj[gt["object_id"]].append(
                    {
                        "seconds": ref_frame["seconds"],
                        "gt_label": gt["label"],
                        "visibility": gt["visibility"],
                        "matched": True,
                        "frame_missing": False,
                        "iou": round(best_iou, 3),
                        "pred_label": best_pred["label"],
                        "pred_track_id": best_pred["track_id"],
                        "pred_conf": round(best_pred["confidence"], 3),
                    }
                )
            else:
                unmatched_refs += 1
                by_gt_obj[gt["object_id"]].append(
                    {
                        "seconds": ref_frame["seconds"],
                        "gt_label": gt["label"],
                        "visibility": gt["visibility"],
                        "matched": False,
                        "frame_missing": False,
                        "iou": 0.0,
                        "pred_label": None,
                        "pred_track_id": None,
                        "pred_conf": None,
                    }
                )

    # Adjacent class-flip counting per predicted track in timestamp order
    track_label_seq: dict[str, list[str]] = defaultdict(list)
    untracked_count = 0
    for f in sorted(frames, key=lambda item: item["seconds"]):
        for o in f["objects"]:
            tid = o["track_id"]
            if tid is None:
                untracked_count += 1
            else:
                track_label_seq[tid].append(o["label"])

    track_flips = {
        tid: {
            "flips": count_adjacent_transitions(seq),
            "labels": dict(Counter(seq)),
        }
        for tid, seq in track_label_seq.items()
        if count_adjacent_transitions(seq) > 0
    }
    total_class_flips = sum(v["flips"] for v in track_flips.values())

    object_reports = {}
    total_id_switches = 0
    for oid, obs in by_gt_obj.items():
        detected = sum(1 for x in obs if x["matched"])
        valid_tids: list[str] = []
        gaps_between_valid = 0
        seen_miss_since_valid = False
        switches_across_gaps = 0
        for x in obs:
            if x["matched"] and x["pred_track_id"] is not None:
                if valid_tids and x["pred_track_id"] != valid_tids[-1] and seen_miss_since_valid:
                    switches_across_gaps += 1
                valid_tids.append(x["pred_track_id"])
                seen_miss_since_valid = False
            elif valid_tids:
                seen_miss_since_valid = True
                gaps_between_valid += 1

        id_switches = count_adjacent_transitions(valid_tids)
        total_id_switches += id_switches
        pred_labels = Counter(x["pred_label"] for x in obs if x["matched"])
        object_reports[oid] = {
            "ref_count": len(obs),
            "detected_count": detected,
            "valid_track_id_sequence": valid_tids,
            "id_switches": id_switches,
            "switches_across_gaps": switches_across_gaps,
            "missed_or_untracked": len(obs) - len(valid_tids),
            "pred_labels": dict(pred_labels),
            "observations": obs,
        }

    return {
        "recording_id": rec_spec["id"],
        "is_development_crop": rec_spec["is_development_crop"],
        "threshold": rec_spec["threshold"],
        "sampled_frames": replay["sampled"],
        "p95_ms": replay["p95_ms"],
        "total_reference_instances": total_refs,
        "spatial_matches": spatial_matches,
        "correct_class_matches": correct_class_matches,
        "mismatched_class_matches": spatial_matches - correct_class_matches,
        "unmatched_references": unmatched_refs,
        "unmatched_predictions_on_eval_frames": unmatched_preds_total,
        "unmatched_ref_frames": unmatched_ref_frames,
        "untracked_detections": untracked_count,
        "tracks_with_class_flips": track_flips,
        "total_class_flips_across_tracks": total_class_flips,
        "total_id_switches_on_refs": total_id_switches,
        "reference_objects": object_reports,
    }


def _parse_utc_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def load_canonical_labels(taxonomy_path: Path = DEFAULT_TAXONOMY_PATH) -> frozenset[str]:
    """Load canonical object class labels plus 'ignore' from taxonomy YAML."""
    data = yaml.safe_load(taxonomy_path.read_text(encoding="utf-8"))
    names = {str(item["name"]) for item in data.get("canonical_classes", [])}
    names.add("ignore")
    return frozenset(names)


def load_split_manifest(splits_path: Path = DEFAULT_SPLITS_PATH) -> dict:
    """Load split isolation manifest JSON."""
    return json.loads(splits_path.read_text(encoding="utf-8"))


def _is_offset_excluded(offset_us: int, excluded_intervals: list[dict]) -> bool:
    for iv in excluded_intervals:
        start = iv.get("start_offset_us")
        end = iv.get("end_offset_us")
        if isinstance(start, int) and isinstance(end, int) and start <= offset_us < end:
            return True
    return False


def _is_valid_bbox_xyxy(box: object) -> bool:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return False
    try:
        x1, y1, x2, y2 = (float(v) for v in box)
    except (TypeError, ValueError):
        return False
    return 0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0


def _resolve_timestamp_offset(
    sample: dict,
    *,
    kind: str,
    sample_id: str,
    capture_start: datetime | None,
    origin_pts_us: int | None,
    duration_us: int | None,
    allow_outside_duration: bool = False,
) -> tuple[int | None, dict | None]:
    """Validate and resolve recording_offset_us from offset_us/source_us/capture_at."""
    raw_offset = sample.get("recording_offset_us")
    if raw_offset is None:
        raw_offset = sample.get("offset_us")
    raw_pts = sample.get("source_us")
    if raw_pts is None:
        raw_pts = sample.get("pts_us")
    if raw_pts is None:
        raw_pts = sample.get("source_pts_us")
    raw_capture = sample.get("capture_at")
    if raw_capture is None:
        raw_capture = sample.get("capture_at_utc")

    offset_us: int | None = None
    if raw_offset is not None:
        if isinstance(raw_offset, bool) or not isinstance(raw_offset, int):
            return None, {
                "kind": kind,
                "id": sample_id,
                "reason": "invalid_offset_type",
                "details": f"offset_us/recording_offset_us must be int, got {raw_offset!r}",
            }
        offset_us = raw_offset

    if raw_pts is not None:
        if isinstance(raw_pts, bool) or not isinstance(raw_pts, int):
            return None, {
                "kind": kind,
                "id": sample_id,
                "reason": "invalid_source_us_type",
                "details": f"source_us/pts_us must be int, got {raw_pts!r}",
            }
        if origin_pts_us is not None:
            pts_offset = raw_pts - origin_pts_us
            if offset_us is None:
                offset_us = pts_offset
            elif offset_us != pts_offset:
                return None, {
                    "kind": kind,
                    "id": sample_id,
                    "reason": "source_us_offset_mismatch",
                    "details": f"source_us - origin_pts_us ({pts_offset}) != offset_us ({offset_us})",
                }

    if raw_capture is not None:
        if not isinstance(raw_capture, str):
            return None, {
                "kind": kind,
                "id": sample_id,
                "reason": "invalid_capture_at_type",
                "details": f"capture_at must be ISO-8601 string, got {raw_capture!r}",
            }
        try:
            capture_dt = _parse_utc_iso(raw_capture)
        except ValueError as exc:
            return None, {
                "kind": kind,
                "id": sample_id,
                "reason": "invalid_capture_at_iso",
                "details": str(exc),
            }
        if capture_start is not None:
            delta_us = round((capture_dt - capture_start).total_seconds() * 1_000_000)
            expected_dt = capture_start + timedelta(microseconds=delta_us)
            if capture_dt != expected_dt:
                delta_us = int((capture_dt - capture_start) // timedelta(microseconds=1))
            if offset_us is None:
                offset_us = delta_us
            elif capture_start + timedelta(microseconds=offset_us) != capture_dt:
                return None, {
                    "kind": kind,
                    "id": sample_id,
                    "reason": "capture_at_offset_mismatch",
                    "details": (
                        f"capture_at {capture_dt.isoformat()} != "
                        f"capture_start + {offset_us}us ({(capture_start + timedelta(microseconds=offset_us)).isoformat()})"
                    ),
                }

    if offset_us is None:
        return None, {
            "kind": kind,
            "id": sample_id,
            "reason": "missing_timestamp_basis",
            "details": "Sample lacks offset_us/recording_offset_us, source_us/pts_us, and capture_at",
        }

    if not allow_outside_duration and duration_us is not None and not (0 <= offset_us < duration_us):
        return None, {
            "kind": kind,
            "id": sample_id,
            "reason": "offset_out_of_bounds",
            "details": f"offset_us={offset_us} outside [0, {duration_us})",
        }
    return offset_us, None


def validate_ml6_sequence(
    seq: dict,
    *,
    allowed_labels: frozenset[str] | None = None,
    splits_manifest: dict | None = None,
) -> list[dict]:
    """Validate an ml6_sequence_v1 sequence against ML.6 contract checks without silent drops."""
    errors: list[dict] = []
    if seq.get("schema_version") != 1:
        errors.append(
            {
                "kind": "sequence",
                "id": str(seq.get("recording_id", "unknown")),
                "reason": "unsupported_schema_version",
                "details": f"Expected schema_version=1, got {seq.get('schema_version')!r}",
            }
        )

    for id_field in ("source_id", "recording_id", "epoch_id"):
        val = seq.get(id_field)
        if not isinstance(val, str) or not val.strip():
            errors.append(
                {
                    "kind": "sequence",
                    "id": str(seq.get("recording_id", "unknown")),
                    "reason": "missing_lineage_id",
                    "details": f"Sequence missing required non-empty {id_field}",
                }
            )

    split = seq.get("split")
    if split not in VALID_SPLITS:
        errors.append(
            {
                "kind": "sequence",
                "id": str(seq.get("recording_id", "unknown")),
                "reason": "invalid_split",
                "details": f"split={split!r} not in {sorted(VALID_SPLITS)}",
            }
        )

    clock_quality = seq.get("clock_quality")
    if clock_quality not in VALID_CLOCK_QUALITIES:
        errors.append(
            {
                "kind": "sequence",
                "id": str(seq.get("recording_id", "unknown")),
                "reason": "invalid_clock_quality",
                "details": f"clock_quality={clock_quality!r} not in {sorted(VALID_CLOCK_QUALITIES)}",
            }
        )

    duration_us = seq.get("duration_us")
    if isinstance(duration_us, bool) or not isinstance(duration_us, int) or duration_us <= 0:
        errors.append(
            {
                "kind": "sequence",
                "id": str(seq.get("recording_id", "unknown")),
                "reason": "invalid_duration_us",
                "details": f"duration_us must be positive int, got {duration_us!r}",
            }
        )
        duration_us = None

    capture_start: datetime | None = None
    raw_start = seq.get("capture_start_utc")
    if not isinstance(raw_start, str):
        errors.append(
            {
                "kind": "sequence",
                "id": str(seq.get("recording_id", "unknown")),
                "reason": "missing_capture_start_utc",
                "details": "capture_start_utc must be ISO-8601 UTC string",
            }
        )
    else:
        try:
            capture_start = _parse_utc_iso(raw_start)
        except ValueError as exc:
            errors.append(
                {
                    "kind": "sequence",
                    "id": str(seq.get("recording_id", "unknown")),
                    "reason": "invalid_capture_start_utc",
                    "details": str(exc),
                }
            )

    if splits_manifest is not None:
        group_splits: dict[str, set[str]] = defaultdict(set)
        for s_name, s_info in splits_manifest.get("splits", {}).items():
            for grp in s_info.get("recording_groups", []):
                group_splits[grp].add(s_name)
        multi = {g: sorted(s) for g, s in group_splits.items() if len(s) > 1}
        if multi:
            errors.append(
                {
                    "kind": "splits_manifest",
                    "id": str(seq.get("recording_id", "unknown")),
                    "reason": "split_overlap_in_manifest",
                    "details": f"recording_groups appear in multiple splits: {multi}",
                }
            )
        rec_group = seq.get("recording_group")
        if rec_group and rec_group in group_splits and split not in group_splits[rec_group]:
            errors.append(
                {
                    "kind": "sequence",
                    "id": str(seq.get("recording_id", "unknown")),
                    "reason": "split_manifest_mismatch",
                    "details": f"recording_group={rec_group} assigned to {sorted(group_splits[rec_group])}, got split={split}",
                }
            )

    zones_by_id: dict[str, int] = {}
    for z_idx, zone in enumerate(seq.get("zones", [])):
        zid = zone.get("zone_id") or zone.get("geometry_id")
        rev = zone.get("revision") if zone.get("revision") is not None else zone.get("geometry_revision")
        if not zid or isinstance(rev, bool) or not isinstance(rev, int) or rev < 1:
            errors.append(
                {
                    "kind": "zone",
                    "id": str(zid or z_idx),
                    "reason": "invalid_zone_definition",
                    "details": f"Zone must define zone_id and int revision >= 1: {zone!r}",
                }
            )
        elif str(zid) in zones_by_id:
            errors.append(
                {
                    "kind": "zone",
                    "id": str(zid),
                    "reason": "duplicate_zone_id",
                    "details": f"Duplicate zone_id {zid!r} in sequence zones[]",
                }
            )
        else:
            zones_by_id[str(zid)] = rev

    for iv_idx, iv in enumerate(seq.get("excluded_intervals", [])):
        s_us = iv.get("start_offset_us")
        e_us = iv.get("end_offset_us")
        if isinstance(s_us, bool) or isinstance(e_us, bool) or not isinstance(s_us, int) or not isinstance(e_us, int) or s_us >= e_us:
            errors.append(
                {
                    "kind": "excluded_interval",
                    "id": str(iv_idx),
                    "reason": "invalid_excluded_interval",
                    "details": f"Expected start_offset_us < end_offset_us, got {iv!r}",
                }
            )

    origin_pts_us = seq.get("origin_pts_us")
    if origin_pts_us is not None and (isinstance(origin_pts_us, bool) or not isinstance(origin_pts_us, int)):
        errors.append(
            {
                "kind": "sequence",
                "id": str(seq.get("recording_id", "unknown")),
                "reason": "invalid_origin_pts_us",
                "details": f"origin_pts_us must be int, got {origin_pts_us!r}",
            }
        )
        origin_pts_us = None

    prev_frame_idx: int | None = None
    prev_offset_us: int | None = None
    inferred_origin_pts: int | None = origin_pts_us
    for idx, frame in enumerate(seq.get("frames", [])):
        f_idx = frame.get("frame_index")
        if isinstance(f_idx, bool) or not isinstance(f_idx, int) or f_idx < 0:
            errors.append(
                {
                    "kind": "gt_frame",
                    "id": str(idx),
                    "reason": "invalid_frame_index",
                    "details": f"frame_index must be int >= 0, got {f_idx!r}",
                }
            )
        elif prev_frame_idx is not None and f_idx <= prev_frame_idx:
            errors.append(
                {
                    "kind": "gt_frame",
                    "id": str(f_idx),
                    "reason": "non_monotonic_frame_index",
                    "details": f"frame_index {f_idx} <= previous {prev_frame_idx}",
                }
            )
        if isinstance(f_idx, int) and not isinstance(f_idx, bool):
            prev_frame_idx = f_idx

        if inferred_origin_pts is None:
            f_pts = frame.get("pts_us") if frame.get("pts_us") is not None else frame.get("source_us")
            f_off = frame.get("offset_us") if frame.get("offset_us") is not None else frame.get("recording_offset_us")
            if isinstance(f_pts, int) and not isinstance(f_pts, bool) and isinstance(f_off, int) and not isinstance(f_off, bool):
                inferred_origin_pts = f_pts - f_off

        offset_us, ts_err = _resolve_timestamp_offset(
            frame,
            kind="gt_frame",
            sample_id=str(f_idx if f_idx is not None else idx),
            capture_start=capture_start,
            origin_pts_us=inferred_origin_pts,
            duration_us=duration_us,
        )
        if ts_err is not None:
            errors.append(ts_err)
        elif prev_offset_us is not None and offset_us <= prev_offset_us:
            errors.append(
                {
                    "kind": "gt_frame",
                    "id": str(f_idx if f_idx is not None else idx),
                    "reason": "non_monotonic_offset_us",
                    "details": f"offset_us {offset_us} <= previous {prev_offset_us}",
                }
            )
        if offset_us is not None:
            prev_offset_us = offset_us

        cov = frame.get("coverage_state", "covered")
        if cov not in VALID_COVERAGE_STATES:
            errors.append(
                {
                    "kind": "gt_frame",
                    "id": str(f_idx if f_idx is not None else idx),
                    "reason": "invalid_coverage_state",
                    "details": f"coverage_state={cov!r} not in {sorted(VALID_COVERAGE_STATES)}",
                }
            )

        for a_idx, ann in enumerate(frame.get("annotations", [])):
            tid = ann.get("track_id")
            if tid is None or str(tid) == "":
                errors.append(
                    {
                        "kind": "gt_annotation",
                        "id": f"frame={f_idx}:ann={a_idx}",
                        "reason": "missing_track_id",
                        "details": "GT annotation missing track_id",
                    }
                )
            label = ann.get("label")
            if allowed_labels is not None and label not in allowed_labels:
                errors.append(
                    {
                        "kind": "gt_annotation",
                        "id": f"frame={f_idx}:ann={a_idx}",
                        "reason": "invalid_label",
                        "details": f"label={label!r} not in canonical taxonomy",
                    }
                )
            box = ann.get("bbox_xyxy") if "bbox_xyxy" in ann else ann.get("xyxy")
            if not _is_valid_bbox_xyxy(box):
                errors.append(
                    {
                        "kind": "gt_annotation",
                        "id": f"frame={f_idx}:ann={a_idx}",
                        "reason": "invalid_bbox_xyxy",
                        "details": f"Invalid normalized bbox_xyxy: {box!r}",
                    }
                )

    seen_event_ids: set[str] = set()
    for e_idx, ev in enumerate(seq.get("events", [])):
        ev_id = str(ev.get("event_id", e_idx))
        if ev.get("event_id") is not None:
            if ev_id in seen_event_ids:
                errors.append(
                    {
                        "kind": "gt_event",
                        "id": ev_id,
                        "reason": "duplicate_event_id",
                        "details": f"Duplicate event_id {ev_id!r} in sequence events[]",
                    }
                )
            seen_event_ids.add(ev_id)
        ev_type = ev.get("event_type")
        if ev_type not in ZONE_CROSSING_EVENT_TYPES:
            errors.append(
                {
                    "kind": "gt_event",
                    "id": ev_id,
                    "reason": "invalid_event_type",
                    "details": f"event_type={ev_type!r} not in {sorted(ZONE_CROSSING_EVENT_TYPES)}",
                }
            )
        zid = ev.get("zone_id") or ev.get("geometry_id")
        rev = ev.get("geometry_revision")
        if not zid or zid not in zones_by_id or zones_by_id[zid] != rev:
            errors.append(
                {
                    "kind": "gt_event",
                    "id": ev_id,
                    "reason": "geometry_linkage_mismatch",
                    "details": f"GT event ({zid}, rev={rev}) does not match zones[] {zones_by_id}",
                }
            )
        obj_cls = ev.get("object_class")
        if allowed_labels is not None and obj_cls not in allowed_labels:
            errors.append(
                {
                    "kind": "gt_event",
                    "id": ev_id,
                    "reason": "invalid_object_class",
                    "details": f"object_class={obj_cls!r} not in canonical taxonomy",
                }
            )
        _, ts_err = _resolve_timestamp_offset(
            ev,
            kind="gt_event",
            sample_id=ev_id,
            capture_start=capture_start,
            origin_pts_us=inferred_origin_pts,
            duration_us=duration_us,
        )
        if ts_err is not None:
            errors.append(ts_err)

    return errors


def _match_with_ignore(
    gt_objs: list[dict],
    ignore_objs: list[dict],
    pred_objs: list[dict],
    iou_threshold: float,
) -> tuple[dict[int, tuple[int, float]], list[int], int]:
    """Match non-ignore GTs against preds, then mask unmatched preds overlapping ignore regions."""
    matches, unmatched_pred_indices = match_frame_bipartite(gt_objs, pred_objs, iou_threshold=iou_threshold)
    if not ignore_objs or not unmatched_pred_indices:
        return matches, unmatched_pred_indices, 0

    kept_unmatched: list[int] = []
    ignored_preds = 0
    for p_idx in unmatched_pred_indices:
        p_box = pred_objs[p_idx]["xyxy"]
        if any(_iou(ig["xyxy"], p_box) >= iou_threshold for ig in ignore_objs):
            ignored_preds += 1
        else:
            kept_unmatched.append(p_idx)
    return matches, kept_unmatched, ignored_preds


def compute_idf1_and_hota(
    eval_frames: list[dict],
    *,
    idf1_iou_threshold: float = 0.50,
    alphas: tuple[float, ...] = HOTA_ALPHAS,
) -> dict:
    """Compute IDF1, IDSW, Frag, and HOTA (DetA/AssA/LocA) over dense covered frames."""
    gt_counts: Counter[str] = Counter()
    pred_counts_idf1: Counter[str] = Counter()
    co_occurrence: Counter[tuple[str, str]] = Counter()

    # Frame-level IDSW / Frag and IDF1 co-occurrence at idf1_iou_threshold
    prev_tid_by_gt: dict[str, str] = {}
    missed_since_match: dict[str, bool] = {}
    id_switches = 0
    fragmentations = 0
    ignored_pred_detections_idf1 = 0

    for frame in eval_frames:
        gt_objs = frame["gt_objects"]
        ignore_objs = frame["ignore_objects"]
        pred_objs = frame["pred_objects"]

        for g in gt_objs:
            gt_counts[g["track_id"]] += 1

        matches, unmatched_preds, ig_cnt = _match_with_ignore(
            gt_objs, ignore_objs, pred_objs, iou_threshold=idf1_iou_threshold
        )
        ignored_pred_detections_idf1 += ig_cnt

        # Non-ignored predictions count toward IDFP denominator
        matched_pred_set = {p_idx for p_idx, _ in matches.values()}
        active_pred_set = matched_pred_set | set(unmatched_preds)
        for p_idx in active_pred_set:
            tid = pred_objs[p_idx]["track_id"]
            if tid is not None:
                pred_counts_idf1[str(tid)] += 1

        # Potential co-occurrences where IoU >= idf1_iou_threshold
        for g in gt_objs:
            for p_idx in active_pred_set:
                p = pred_objs[p_idx]
                if p["track_id"] is not None and _iou(g["xyxy"], p["xyxy"]) >= idf1_iou_threshold:
                    co_occurrence[(g["track_id"], str(p["track_id"]))] += 1

        for g_idx, g in enumerate(gt_objs):
            gid = g["track_id"]
            if g_idx in matches:
                p_idx, _ = matches[g_idx]
                pid = pred_objs[p_idx]["track_id"]
                if pid is not None:
                    pid_str = str(pid)
                    if gid in prev_tid_by_gt:
                        if prev_tid_by_gt[gid] != pid_str:
                            id_switches += 1
                        if missed_since_match.get(gid, False):
                            fragmentations += 1
                    prev_tid_by_gt[gid] = pid_str
                    missed_since_match[gid] = False
                elif gid in prev_tid_by_gt:
                    missed_since_match[gid] = True
            elif gid in prev_tid_by_gt:
                missed_since_match[gid] = True

    gt_ids = sorted(gt_counts.keys())
    pred_ids = sorted(pred_counts_idf1.keys())
    idtp = 0
    if gt_ids and pred_ids:
        cost = np.zeros((len(gt_ids), len(pred_ids)), dtype=np.float64)
        for i, gid in enumerate(gt_ids):
            for j, pid in enumerate(pred_ids):
                cost[i, j] = -float(co_occurrence[(gid, pid)])
        r_ind, c_ind = linear_sum_assignment(cost)
        for r, c in zip(r_ind, c_ind, strict=False):
            idtp += co_occurrence[(gt_ids[r], pred_ids[c])]

    total_gt = sum(gt_counts.values())
    total_pred = sum(pred_counts_idf1.values())
    idfn = total_gt - idtp
    idfp = total_pred - idtp
    idf1 = (2.0 * idtp) / (2.0 * idtp + idfp + idfn) if (2 * idtp + idfp + idfn) > 0 else 1.0
    idp = idtp / (idtp + idfp) if (idtp + idfp) > 0 else (1.0 if total_gt == 0 else 0.0)
    idr = idtp / (idtp + idfn) if (idtp + idfn) > 0 else (1.0 if total_pred == 0 else 0.0)

    # HOTA sweep across alphas
    hota_vals: list[float] = []
    det_a_vals: list[float] = []
    ass_a_vals: list[float] = []
    loc_a_vals: list[float] = []

    for alpha in alphas:
        tp_pairs: list[tuple[str, str]] = []
        tpa_counts: Counter[tuple[str, str]] = Counter()
        pred_counts_alpha: Counter[str] = Counter()
        fn_alpha = 0
        fp_alpha = 0
        iou_sum = 0.0

        for frame in eval_frames:
            gt_objs = frame["gt_objects"]
            ignore_objs = frame["ignore_objects"]
            pred_objs = frame["pred_objects"]

            matches, unmatched_preds, _ = _match_with_ignore(
                gt_objs, ignore_objs, pred_objs, iou_threshold=alpha
            )
            matched_pred_set = {p_idx for p_idx, _ in matches.values()}
            for p_idx in matched_pred_set | set(unmatched_preds):
                tid = pred_objs[p_idx]["track_id"]
                if tid is not None:
                    pred_counts_alpha[str(tid)] += 1

            fn_alpha += len(gt_objs) - len(matches)
            fp_alpha += len(unmatched_preds)
            for g_idx, (p_idx, iou_val) in matches.items():
                gid = gt_objs[g_idx]["track_id"]
                pid = pred_objs[p_idx]["track_id"]
                iou_sum += iou_val
                if pid is not None:
                    pair = (gid, str(pid))
                    tp_pairs.append(pair)
                    tpa_counts[pair] += 1

        tp_alpha = len(tp_pairs)
        det_denom = tp_alpha + fn_alpha + fp_alpha
        det_a = tp_alpha / det_denom if det_denom > 0 else 1.0

        if tp_alpha > 0:
            loc_a_vals.append(iou_sum / tp_alpha)
            ass_sum = 0.0
            for gid, pid in tp_pairs:
                tpa = tpa_counts[(gid, pid)]
                fna = gt_counts[gid] - tpa
                fpa = pred_counts_alpha[pid] - tpa
                ass_sum += tpa / (tpa + fna + fpa)
            ass_a = ass_sum / tp_alpha
        else:
            ass_a = 1.0 if (total_gt == 0 and len(pred_counts_alpha) == 0) else 0.0

        det_a_vals.append(det_a)
        ass_a_vals.append(ass_a)
        hota_vals.append(float(np.sqrt(det_a * ass_a)))

    return {
        "idf1_iou_threshold": idf1_iou_threshold,
        "idtp": idtp,
        "idfp": idfp,
        "idfn": idfn,
        "idf1": round(idf1, 6),
        "idp": round(idp, 6),
        "idr": round(idr, 6),
        "id_switches": id_switches,
        "fragmentations": fragmentations,
        "gt_detections": total_gt,
        "pred_detections": total_pred,
        "ignored_pred_detections": ignored_pred_detections_idf1,
        "hota": round(float(np.mean(hota_vals)), 6) if hota_vals else 0.0,
        "det_a": round(float(np.mean(det_a_vals)), 6) if det_a_vals else 0.0,
        "ass_a": round(float(np.mean(ass_a_vals)), 6) if ass_a_vals else 0.0,
        "loc_a": round(float(np.mean(loc_a_vals)), 6) if loc_a_vals else 0.0,
    }


def evaluate_zone_events(
    gt_events: list[dict],
    pred_events: list[dict],
    *,
    zones_by_id: dict[str, int],
    excluded_intervals: list[dict],
    capture_start: datetime | None,
    origin_pts_us: int | None,
    duration_us: int | None,
    default_tolerance_us: int = DEFAULT_EVENT_TOLERANCE_US,
) -> dict:
    """Evaluate ±1.0 s zone-crossing precision, recall, and latency with geometry_revision checks."""
    invalid_samples: list[dict] = []
    excluded_events_count = 0
    initial_occupancy_excluded = 0

    eligible_gt: list[dict] = []
    for idx, ev in enumerate(gt_events):
        ev_id = str(ev.get("event_id", idx))
        if ev.get("event_type") == "object_entered_zone" and ev.get("initial_occupancy", False):
            initial_occupancy_excluded += 1
            continue
        offset_us, ts_err = _resolve_timestamp_offset(
            ev,
            kind="gt_event",
            sample_id=ev_id,
            capture_start=capture_start,
            origin_pts_us=origin_pts_us,
            duration_us=duration_us,
        )
        if ts_err is not None or offset_us is None:
            if ts_err is not None:
                invalid_samples.append(ts_err)
            continue
        if _is_offset_excluded(offset_us, excluded_intervals):
            excluded_events_count += 1
            continue
        eligible_gt.append(
            {
                "event_id": ev_id,
                "event_type": ev.get("event_type"),
                "zone_id": ev.get("zone_id") or ev.get("geometry_id"),
                "geometry_revision": ev.get("geometry_revision"),
                "object_class": ev.get("object_class"),
                "offset_us": offset_us,
                "tolerance_us": int(ev.get("tolerance_us", default_tolerance_us)),
            }
        )

    eligible_pred: list[dict] = []
    geometry_revision_mismatches: list[dict] = []
    for idx, ev in enumerate(pred_events):
        ev_id = str(ev.get("event_id", f"pred-{idx}"))
        ev_type = ev.get("event_type")
        if ev_type not in ZONE_CROSSING_EVENT_TYPES:
            continue
        # Support confirmation_us when recording_offset_us/offset_us/capture_at are absent
        ev_for_ts = dict(ev)
        if (
            ev_for_ts.get("recording_offset_us") is None
            and ev_for_ts.get("offset_us") is None
            and ev_for_ts.get("source_us") is None
            and ev_for_ts.get("capture_at") is None
            and ev_for_ts.get("capture_at_utc") is None
            and ev_for_ts.get("confirmation_us") is not None
        ):
            ev_for_ts["source_us"] = ev_for_ts["confirmation_us"]
        offset_us, ts_err = _resolve_timestamp_offset(
            ev_for_ts,
            kind="pred_event",
            sample_id=ev_id,
            capture_start=capture_start,
            origin_pts_us=origin_pts_us,
            duration_us=duration_us,
        )
        if ts_err is not None or offset_us is None:
            if ts_err is not None:
                invalid_samples.append(ts_err)
            continue
        if _is_offset_excluded(offset_us, excluded_intervals):
            excluded_events_count += 1
            continue

        zid = ev.get("zone_id") or ev.get("geometry_id")
        rev = ev.get("geometry_revision")
        expected_rev = zones_by_id.get(str(zid)) if zid is not None else None
        if expected_rev is not None and rev != expected_rev:
            geometry_revision_mismatches.append(
                {
                    "pred_event_id": ev_id,
                    "event_type": ev_type,
                    "zone_id": zid,
                    "pred_geometry_revision": rev,
                    "expected_geometry_revision": expected_rev,
                    "offset_us": offset_us,
                }
            )
        eligible_pred.append(
            {
                "event_id": ev_id,
                "event_type": ev_type,
                "zone_id": zid,
                "geometry_revision": rev,
                "object_class": ev.get("object_class"),
                "offset_us": offset_us,
            }
        )

    m = len(eligible_gt)
    n = len(eligible_pred)
    matched_gt_to_pred: dict[int, int] = {}
    matched_preds: set[int] = set()
    if m > 0 and n > 0:
        cost = np.full((m, n + m), 1e12, dtype=np.float64)
        valid_pairs: set[tuple[int, int]] = set()
        for i, gt in enumerate(eligible_gt):
            cost[i, n + i] = 0.0
            for j, pred in enumerate(eligible_pred):
                if (
                    pred["event_type"] == gt["event_type"]
                    and pred["zone_id"] == gt["zone_id"]
                    and pred["geometry_revision"] == gt["geometry_revision"]
                    and pred["object_class"] == gt["object_class"]
                ):
                    err_us = abs(pred["offset_us"] - gt["offset_us"])
                    if err_us <= gt["tolerance_us"]:
                        cost[i, j] = -1e9 + float(err_us)
                        valid_pairs.add((i, j))
        r_ind, c_ind = linear_sum_assignment(cost)
        for r, c in zip(r_ind, c_ind, strict=False):
            if c < n and (int(r), int(c)) in valid_pairs:
                matched_gt_to_pred[int(r)] = int(c)
                matched_preds.add(int(c))

    tp = len(matched_gt_to_pred)
    fn = m - tp
    fp = n - tp
    precision = tp / (tp + fp) if (tp + fp) > 0 else (1.0 if fn == 0 else 0.0)
    recall = tp / (tp + fn) if (tp + fn) > 0 else (1.0 if fp == 0 else 0.0)

    signed_errors_ms = [
        (eligible_pred[p_idx]["offset_us"] - eligible_gt[g_idx]["offset_us"]) / 1000.0
        for g_idx, p_idx in matched_gt_to_pred.items()
    ]
    p50_ms = round(float(np.percentile(signed_errors_ms, 50)), 3) if signed_errors_ms else None
    p95_ms = round(float(np.percentile(signed_errors_ms, 95)), 3) if signed_errors_ms else None

    # Count unmatched predictions that matched a GT event's type/zone/class/time (duplicate crossings)
    duplicate_crossing_fp_count = 0
    for j, pred in enumerate(eligible_pred):
        if j in matched_preds:
            continue
        if any(
            pred["event_type"] == gt["event_type"]
            and pred["zone_id"] == gt["zone_id"]
            and pred["geometry_revision"] == gt["geometry_revision"]
            and pred["object_class"] == gt["object_class"]
            and abs(pred["offset_us"] - gt["offset_us"]) <= gt["tolerance_us"]
            for gt in eligible_gt
        ):
            duplicate_crossing_fp_count += 1

    by_type: dict[str, dict] = {}
    for etype in sorted(ZONE_CROSSING_EVENT_TYPES):
        t_tp = sum(1 for g_idx in matched_gt_to_pred if eligible_gt[g_idx]["event_type"] == etype)
        t_gt = sum(1 for gt in eligible_gt if gt["event_type"] == etype)
        t_pr = sum(1 for pred in eligible_pred if pred["event_type"] == etype)
        t_fn = t_gt - t_tp
        t_fp = t_pr - t_tp
        by_type[etype] = {
            "tp": t_tp,
            "fp": t_fp,
            "fn": t_fn,
            "precision": round(t_tp / (t_tp + t_fp), 6) if (t_tp + t_fp) > 0 else (1.0 if t_fn == 0 else 0.0),
            "recall": round(t_tp / (t_tp + t_fn), 6) if (t_tp + t_fn) > 0 else (1.0 if t_fp == 0 else 0.0),
        }

    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "p50_error_ms": p50_ms,
        "p95_error_ms": p95_ms,
        "by_event_type": by_type,
        "duplicate_crossing_fp_count": duplicate_crossing_fp_count,
        "geometry_revision_mismatch_count": len(geometry_revision_mismatches),
        "geometry_revision_mismatches": geometry_revision_mismatches,
        "excluded_events_count": excluded_events_count,
        "initial_occupancy_excluded_count": initial_occupancy_excluded,
        "invalid_samples": invalid_samples,
    }


def evaluate_ml6_sequence(
    seq: dict,
    predictions: dict,
    *,
    allowed_labels: frozenset[str] | None = None,
    splits_manifest: dict | None = None,
    idf1_iou_threshold: float = 0.50,
    strict: bool = False,
) -> dict:
    """Evaluate a single ml6_sequence_v1 sequence against dense predictions and events."""
    if allowed_labels is None and DEFAULT_TAXONOMY_PATH.exists():
        allowed_labels = load_canonical_labels(DEFAULT_TAXONOMY_PATH)
    if splits_manifest is None and DEFAULT_SPLITS_PATH.exists():
        splits_manifest = load_split_manifest(DEFAULT_SPLITS_PATH)

    invalid_samples = validate_ml6_sequence(
        seq, allowed_labels=allowed_labels, splits_manifest=splits_manifest
    )

    capture_start: datetime | None = None
    if isinstance(seq.get("capture_start_utc"), str):
        try:
            capture_start = _parse_utc_iso(seq["capture_start_utc"])
        except ValueError:
            capture_start = None
    duration_us = seq.get("duration_us") if isinstance(seq.get("duration_us"), int) else None
    origin_pts_us = seq.get("origin_pts_us") if isinstance(seq.get("origin_pts_us"), int) else None
    if origin_pts_us is None:
        for fr in seq.get("frames", []):
            f_pts = fr.get("pts_us") if fr.get("pts_us") is not None else fr.get("source_us")
            f_off = fr.get("offset_us") if fr.get("offset_us") is not None else fr.get("recording_offset_us")
            if isinstance(f_pts, int) and isinstance(f_off, int):
                origin_pts_us = f_pts - f_off
                break

    excluded_intervals = [
        iv
        for iv in seq.get("excluded_intervals", [])
        if isinstance(iv.get("start_offset_us"), int)
        and isinstance(iv.get("end_offset_us"), int)
        and iv["start_offset_us"] < iv["end_offset_us"]
    ]
    zones_by_id = {
        str(z.get("zone_id") or z.get("geometry_id")): int(
            z.get("revision") if z.get("revision") is not None else z.get("geometry_revision")
        )
        for z in seq.get("zones", [])
        if (z.get("zone_id") or z.get("geometry_id"))
        and isinstance(z.get("revision") if z.get("revision") is not None else z.get("geometry_revision"), int)
    }

    # Validate & index predicted frames by offset_us (reporting invalid timestamp bases without silent drops)
    pred_frames_by_offset: dict[int, list[dict]] = {}
    for p_idx, p_frame in enumerate(predictions.get("frames", [])):
        p_offset, p_err = _resolve_timestamp_offset(
            p_frame,
            kind="pred_frame",
            sample_id=str(p_frame.get("frame_index", p_idx)),
            capture_start=capture_start,
            origin_pts_us=origin_pts_us,
            duration_us=duration_us,
        )
        if p_err is not None or p_offset is None:
            if p_err is not None:
                invalid_samples.append(p_err)
            continue
        if p_offset in pred_frames_by_offset:
            invalid_samples.append(
                {
                    "kind": "pred_frame",
                    "id": str(p_frame.get("frame_index", p_idx)),
                    "reason": "duplicate_pred_frame_offset",
                    "details": f"Duplicate predicted frame at offset_us={p_offset}",
                }
            )
            continue
        preds_norm: list[dict] = []
        for obj in p_frame.get("objects", []):
            box = obj.get("xyxy") if "xyxy" in obj else obj.get("bbox_xyxy")
            if not _is_valid_bbox_xyxy(box):
                invalid_samples.append(
                    {
                        "kind": "pred_object",
                        "id": f"offset={p_offset}",
                        "reason": "invalid_bbox_xyxy",
                        "details": f"Invalid predicted bbox: {box!r}",
                    }
                )
                continue
            preds_norm.append(
                {
                    "track_id": obj.get("track_id"),
                    "label": obj.get("label"),
                    "xyxy": [float(v) for v in box],
                }
            )
        pred_frames_by_offset[p_offset] = preds_norm

    eval_frames: list[dict] = []
    excluded_frames_count = 0
    gt_track_ids: set[str] = set()
    pred_track_ids: set[str] = set()

    for idx, gt_frame in enumerate(seq.get("frames", [])):
        gt_offset, gt_err = _resolve_timestamp_offset(
            gt_frame,
            kind="gt_frame",
            sample_id=str(gt_frame.get("frame_index", idx)),
            capture_start=capture_start,
            origin_pts_us=origin_pts_us,
            duration_us=duration_us,
        )
        if gt_err is not None or gt_offset is None:
            continue
        cov = gt_frame.get("coverage_state", "covered")
        if cov != "covered" or _is_offset_excluded(gt_offset, excluded_intervals):
            excluded_frames_count += 1
            continue

        gt_objs: list[dict] = []
        ignore_objs: list[dict] = []
        for ann in gt_frame.get("annotations", []):
            box = ann.get("bbox_xyxy") if "bbox_xyxy" in ann else ann.get("xyxy")
            if not _is_valid_bbox_xyxy(box):
                continue
            tid = str(ann.get("track_id", ""))
            if not tid:
                continue
            label = ann.get("label")
            vis = ann.get("visibility", "visible")
            entry = {"track_id": tid, "label": label, "xyxy": [float(v) for v in box]}
            if label == "ignore" or vis == "occluded_full":
                ignore_objs.append(entry)
            else:
                gt_objs.append(entry)
                gt_track_ids.add(tid)

        pred_objs = pred_frames_by_offset.get(gt_offset, [])
        for p in pred_objs:
            if p["track_id"] is not None:
                pred_track_ids.add(str(p["track_id"]))

        eval_frames.append(
            {
                "offset_us": gt_offset,
                "gt_objects": gt_objs,
                "ignore_objects": ignore_objs,
                "pred_objects": pred_objs,
            }
        )

    tracking_metrics = compute_idf1_and_hota(eval_frames, idf1_iou_threshold=idf1_iou_threshold)
    event_metrics = evaluate_zone_events(
        seq.get("events", []),
        predictions.get("events", []),
        zones_by_id=zones_by_id,
        excluded_intervals=excluded_intervals,
        capture_start=capture_start,
        origin_pts_us=origin_pts_us,
        duration_us=duration_us,
    )
    invalid_samples.extend(event_metrics.pop("invalid_samples", []))

    if strict and invalid_samples:
        raise ValueError(f"ML.6 sequence validation failed with {len(invalid_samples)} error(s): {invalid_samples[0]}")

    return {
        "schema_version": seq.get("schema_version"),
        "recording_id": seq.get("recording_id"),
        "annotation_revision": seq.get("annotation_revision"),
        "split": seq.get("split"),
        "recording_group": seq.get("recording_group"),
        "valid": len(invalid_samples) == 0,
        "invalid_sample_count": len(invalid_samples),
        "invalid_samples": invalid_samples,
        "counts": {
            "total_gt_frames": len(seq.get("frames", [])),
            "evaluated_frames": len(eval_frames),
            "excluded_frames": excluded_frames_count,
            "gt_tracks": len(gt_track_ids),
            "pred_tracks": len(pred_track_ids),
            "gt_events": len(seq.get("events", [])),
            "pred_events": len(predictions.get("events", [])),
            "excluded_events": event_metrics["excluded_events_count"],
        },
        "tracking": tracking_metrics,
        "events": event_metrics,
    }


def evaluate_ml6_manifest(
    manifest: dict | list[dict],
    predictions_by_recording: dict[str, dict],
    *,
    allowed_labels: frozenset[str] | None = None,
    splits_manifest: dict | None = None,
    idf1_iou_threshold: float = 0.50,
    strict: bool = False,
) -> dict:
    """Evaluate a collection of ml6_sequence_v1 clips and aggregate strictly by split."""
    sequences = manifest.get("sequences", []) if isinstance(manifest, dict) else manifest
    per_clip: list[dict] = []
    by_split: dict[str, list[dict]] = defaultdict(list)
    seen_recording_ids: set[str] = set()
    duplicate_recording_ids: list[str] = []
    missing_prediction_recording_ids: list[str] = []

    for seq in sequences:
        rec_id = str(seq.get("recording_id", ""))
        if rec_id in seen_recording_ids:
            duplicate_recording_ids.append(rec_id)
            if strict:
                raise ValueError(f"Duplicate recording_id in ML.6 manifest: {rec_id!r}")
        seen_recording_ids.add(rec_id)
        if predictions_by_recording and rec_id not in predictions_by_recording:
            missing_prediction_recording_ids.append(rec_id)
            if strict:
                raise ValueError(f"Missing predictions for recording_id: {rec_id!r}")
        preds = predictions_by_recording.get(rec_id, {"frames": [], "events": []})
        rep = evaluate_ml6_sequence(
            seq,
            preds,
            allowed_labels=allowed_labels,
            splits_manifest=splits_manifest,
            idf1_iou_threshold=idf1_iou_threshold,
            strict=strict,
        )
        per_clip.append(rep)
        by_split[str(rep.get("split") or "unknown")].append(rep)

    split_summaries: dict[str, dict] = {}
    for split_name, reps in sorted(by_split.items()):
        idtp = sum(r["tracking"]["idtp"] for r in reps)
        idfp = sum(r["tracking"]["idfp"] for r in reps)
        idfn = sum(r["tracking"]["idfn"] for r in reps)
        idf1 = (2.0 * idtp) / (2.0 * idtp + idfp + idfn) if (2 * idtp + idfp + idfn) > 0 else 1.0
        ev_tp = sum(r["events"]["tp"] for r in reps)
        ev_fp = sum(r["events"]["fp"] for r in reps)
        ev_fn = sum(r["events"]["fn"] for r in reps)
        ev_prec = ev_tp / (ev_tp + ev_fp) if (ev_tp + ev_fp) > 0 else (1.0 if ev_fn == 0 else 0.0)
        ev_rec = ev_tp / (ev_tp + ev_fn) if (ev_tp + ev_fn) > 0 else (1.0 if ev_fp == 0 else 0.0)
        split_summaries[split_name] = {
            "clip_count": len(reps),
            "invalid_sample_count": sum(r["invalid_sample_count"] for r in reps),
            "evaluated_frames": sum(r["counts"]["evaluated_frames"] for r in reps),
            "excluded_frames": sum(r["counts"]["excluded_frames"] for r in reps),
            "gt_tracks": sum(r["counts"]["gt_tracks"] for r in reps),
            "pred_tracks": sum(r["counts"]["pred_tracks"] for r in reps),
            "tracking": {
                "idf1": round(idf1, 6),
                "idtp": idtp,
                "idfp": idfp,
                "idfn": idfn,
                "id_switches": sum(r["tracking"]["id_switches"] for r in reps),
                "fragmentations": sum(r["tracking"]["fragmentations"] for r in reps),
                "hota_mean": round(float(np.mean([r["tracking"]["hota"] for r in reps])), 6),
                "det_a_mean": round(float(np.mean([r["tracking"]["det_a"] for r in reps])), 6),
                "ass_a_mean": round(float(np.mean([r["tracking"]["ass_a"] for r in reps])), 6),
                "loc_a_mean": round(float(np.mean([r["tracking"]["loc_a"] for r in reps])), 6),
            },
            "events": {
                "tp": ev_tp,
                "fp": ev_fp,
                "fn": ev_fn,
                "precision": round(ev_prec, 6),
                "recall": round(ev_rec, 6),
                "geometry_revision_mismatch_count": sum(
                    r["events"]["geometry_revision_mismatch_count"] for r in reps
                ),
            },
        }

    return {
        "schema_version": 1,
        "idf1_iou_threshold": idf1_iou_threshold,
        "duplicate_recording_ids": duplicate_recording_ids,
        "missing_prediction_recording_ids": missing_prediction_recording_ids,
        "splits": split_summaries,
        "results": per_clip,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=Path("benchmarks/warehouse_reference.json"))
    parser.add_argument("--ml6-manifest", type=Path, default=None, help="Path to ml6_sequence_v1 JSON manifest")
    parser.add_argument("--predictions", type=Path, default=None, help="Path to predictions JSON keyed by recording_id")
    parser.add_argument("--splits", type=Path, default=DEFAULT_SPLITS_PATH)
    parser.add_argument("--taxonomy", type=Path, default=DEFAULT_TAXONOMY_PATH)
    parser.add_argument("--model", default="warehouse-loco")
    parser.add_argument("--no-class-smoothing", action="store_true", help="Disable track class smoothing for baseline comparison")
    parser.add_argument("--out", type=Path, default=Path(".models/warehouse/eval_report.json"))
    args = parser.parse_args()

    if args.ml6_manifest is not None:
        manifest = json.loads(args.ml6_manifest.read_text(encoding="utf-8"))
        preds = json.loads(args.predictions.read_text(encoding="utf-8")) if args.predictions else {}
        allowed = load_canonical_labels(args.taxonomy) if args.taxonomy.exists() else None
        splits_manifest = load_split_manifest(args.splits) if args.splits.exists() else None
        report = evaluate_ml6_manifest(
            manifest,
            preds,
            allowed_labels=allowed,
            splits_manifest=splits_manifest,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        for s_name, s_rep in report["splits"].items():
            print(
                f"[split={s_name}] clips={s_rep['clip_count']} "
                f"IDF1={s_rep['tracking']['idf1']:.4f} HOTA={s_rep['tracking']['hota_mean']:.4f} "
                f"ev_P={s_rep['events']['precision']:.4f} ev_R={s_rep['events']['recall']:.4f} "
                f"invalid={s_rep['invalid_sample_count']}"
            )
        return

    ref = json.loads(args.reference.read_text(encoding="utf-8"))
    smoothing = not args.no_class_smoothing
    results = []
    for rec in ref["recordings"]:
        vpath = Path(rec["video_path"])
        _verify_file_sha256(vpath, rec.get("sha256", ""))
        replay = replay_recording(vpath, args.model, rec["threshold"], class_smoothing=smoothing)
        report = evaluate_recording(rec, replay)
        results.append(report)
        print(
            f"[{report['recording_id']}] crop={report['is_development_crop']} "
            f"smoothing={smoothing} sampled={report['sampled_frames']} p95={report['p95_ms']}ms "
            f"spatial={report['spatial_matches']}/{report['total_reference_instances']} "
            f"class_ok={report['correct_class_matches']}/{report['total_reference_instances']} "
            f"flips={report['total_class_flips_across_tracks']} id_switches={report['total_id_switches_on_refs']}"
        )
        for oid, orep in report["reference_objects"].items():
            print(
                f"   {oid}: detected={orep['detected_count']}/{orep['ref_count']} "
                f"tids={orep['valid_track_id_sequence']} switches={orep['id_switches']} labels={orep['pred_labels']}"
            )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"model": args.model, "class_smoothing": smoothing, "results": results}, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
