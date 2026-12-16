"""Reproducible warehouse tracking evaluation against independent reference annotations."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from vision.engine import VisionEngine
from vision.processing import FrameInput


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


def replay_recording(video_path: Path, model_id: str, threshold: float) -> dict:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS)
    engine = VisionEngine.from_model_id(model_id, display_threshold=threshold)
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


def evaluate_recording(rec_spec: dict, replay: dict, iou_threshold: float = 0.25) -> dict:
    frames = replay["frames"]
    by_gt_obj: dict[str, list[dict]] = defaultdict(list)

    for ref_frame in rec_spec["frames"]:
        target_s = ref_frame["seconds"]
        nearest = min(frames, key=lambda f: abs(f["seconds"] - target_s))
        preds = nearest["objects"]

        for gt in ref_frame["objects"]:
            best_pred = None
            best_iou = 0.0
            for p in preds:
                score = _iou(gt["xyxy"], p["xyxy"])
                if score > best_iou:
                    best_iou = score
                    best_pred = p
            matched = best_pred is not None and best_iou >= iou_threshold
            by_gt_obj[gt["object_id"]].append(
                {
                    "seconds": ref_frame["seconds"],
                    "gt_label": gt["label"],
                    "visibility": gt["visibility"],
                    "matched": matched,
                    "iou": round(best_iou, 3),
                    "pred_label": best_pred["label"] if matched else None,
                    "pred_track_id": best_pred["track_id"] if matched else None,
                    "pred_conf": round(best_pred["confidence"], 3) if matched else None,
                }
            )

    # Also summarize track stability across the full replay
    track_labels: dict[str, Counter] = defaultdict(Counter)
    track_spans: dict[str, list[float]] = defaultdict(list)
    untracked_count = 0
    for f in frames:
        for o in f["objects"]:
            tid = o["track_id"]
            if tid is None:
                untracked_count += 1
            else:
                track_labels[tid][o["label"]] += 1
                track_spans[tid].append(f["seconds"])

    class_flips_total = sum(max(0, len(c) - 1) for c in track_labels.values())
    multi_class_tracks = {
        tid: dict(cnt) for tid, cnt in track_labels.items() if len(cnt) > 1
    }

    object_reports = {}
    for oid, obs in by_gt_obj.items():
        detected = sum(1 for x in obs if x["matched"])
        tids = [x["pred_track_id"] for x in obs if x["matched"] and x["pred_track_id"] is not None]
        distinct_tids = list(dict.fromkeys(tids))
        pred_labels = Counter(x["pred_label"] for x in obs if x["matched"])
        object_reports[oid] = {
            "ref_count": len(obs),
            "detected_count": detected,
            "distinct_track_ids": distinct_tids,
            "id_switches": max(0, len(distinct_tids) - 1),
            "pred_labels": dict(pred_labels),
            "observations": obs,
        }

    return {
        "recording_id": rec_spec["id"],
        "is_development_crop": rec_spec["is_development_crop"],
        "threshold": rec_spec["threshold"],
        "sampled_frames": replay["sampled"],
        "p95_ms": replay["p95_ms"],
        "untracked_detections": untracked_count,
        "tracks_with_class_flips": multi_class_tracks,
        "total_class_flips_across_tracks": class_flips_total,
        "reference_objects": object_reports,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=Path("benchmarks/warehouse_reference.json"))
    parser.add_argument("--model", default="warehouse-loco")
    parser.add_argument("--out", type=Path, default=Path(".models/warehouse/eval_report.json"))
    args = parser.parse_args()

    ref = json.loads(args.reference.read_text(encoding="utf-8"))
    results = []
    for rec in ref["recordings"]:
        replay = replay_recording(Path(rec["video_path"]), args.model, rec["threshold"])
        report = evaluate_recording(rec, replay)
        results.append(report)
        print(
            f"[{report['recording_id']}] crop={report['is_development_crop']} "
            f"sampled={report['sampled_frames']} p95={report['p95_ms']}ms "
            f"untracked={report['untracked_detections']} "
            f"multi_class_tracks={report['tracks_with_class_flips']}"
        )
        for oid, orep in report["reference_objects"].items():
            print(
                f"   {oid}: detected={orep['detected_count']}/{orep['ref_count']} "
                f"tids={orep['distinct_track_ids']} labels={orep['pred_labels']}"
            )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"model": args.model, "results": results}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
