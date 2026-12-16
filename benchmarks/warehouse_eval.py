"""Reproducible warehouse tracking evaluation against independent reference annotations."""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from vision.engine import VisionEngine
from vision.processing import FrameInput
from vision.tracking import TrackerConfig

TIME_MATCH_TOLERANCE_S = 0.12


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=Path("benchmarks/warehouse_reference.json"))
    parser.add_argument("--model", default="warehouse-loco")
    parser.add_argument("--no-class-smoothing", action="store_true", help="Disable track class smoothing for baseline comparison")
    parser.add_argument("--out", type=Path, default=Path(".models/warehouse/eval_report.json"))
    args = parser.parse_args()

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
