"""C.3 warehouse detector comparison benchmark (ML.4 + OP.3).

Evaluates pinned detector candidates on identical authorized frames from
benchmarks/warehouse_reference.json and benchmarks latency/memory/throughput
on representative 1080p warehouse frames plus the VisionProcess worker boundary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import cv2
import numpy as np
import psutil

from backend.app.streams.process import VisionProcess
from benchmarks.warehouse_eval import match_frame_bipartite
from vision.contracts import TimeBase
from vision.detection import ModelSpecification, create_detector
from vision.engine import VisionEngine
from vision.processing import FrameInput, bgr_to_rgb, normalize_boxes
from vision.tracking import TrackerConfig

WAREHOUSE_CLASSES = ("forklift", "pallet")

CANDIDATE_MATRIX: dict[str, dict[str, Any]] = {
    "mobilenet-ssd": {
        "adapter": "MobileNetSSDAdapter",
        "runtime": "opencv-dnn-caffe (opencv-python==4.12.0.88)",
        "weights_path": ".models/mobilenet_iter_73000.caffemodel",
        "weights_sha256": "52eed8be80522c152a17fb56740de705b79881bde1a167e0e747310523685fc7",
        "license": "MIT (chuanqi305/MobileNet-SSD)",
        "distributable": True,
        "input_resolution": "300x300 (BGR blob resize)",
        "supported_warehouse_classes": [],
        "unsupported_warehouse_classes": ["forklift", "pallet"],
    },
    "warehouse-loco": {
        "adapter": "WarehouseDetector",
        "runtime": "onnxruntime==1.32.0 (CPUExecutionProvider)",
        "weights_path": ".models/warehouse/loco.onnx",
        "weights_sha256": "3760e6c7dac8016e6bbf3038487281282380d72f22660fc58a5b42329d4370f8",
        "license": "AGPL-3.0 (benchmark-only; quarantined for commercial distribution)",
        "distributable": False,
        "input_resolution": "640x640 (letterbox)",
        "supported_warehouse_classes": ["forklift", "pallet"],
        "unsupported_warehouse_classes": [],
    },
    "roboflow:rfdetr-nano": {
        "adapter": "RoboflowInferenceAdapter",
        "runtime": "roboflow/roboflow-inference-server-cpu:1.10.2@sha256:e39d2f1bc5d155a63cf1f4cdd7d2a201b11276bbe7ddc88510c9d861bc708684",
        "weights_path": "coco/38 (5362b72bfb9f01d2e0b8cba2048d932c)",
        "weights_sha256": "479d018567c73d71db16690379d68567b0a70428769020a05481ef96fb595f8d",
        "license": "Apache-2.0 (roboflow/inference core + roboflow/rf-detr Nano)",
        "distributable": True,
        "input_resolution": "1920x1080 client -> 384x384 server-side resize",
        "supported_warehouse_classes": [],
        "unsupported_warehouse_classes": ["forklift", "pallet"],
    },
}


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    return round(float(np.percentile(values, p)), 3)


def _spec_for_model(model_id: str, confidence_floor: float, roboflow_endpoint: str) -> ModelSpecification:
    extra: dict[str, Any] = {}
    if model_id.startswith("roboflow:"):
        extra = {"endpoint": roboflow_endpoint, "timeout_s": 30.0}
    return ModelSpecification(model_id=model_id, device="cpu", confidence_floor=confidence_floor, extra=extra)


def evaluate_reference_frames(
    model_id: str,
    ref_data: dict[str, Any],
    roboflow_endpoint: str,
    iou_threshold: float = 0.25,
) -> list[dict[str, Any]]:
    """Evaluate a detector on the exact annotated frames in warehouse_reference.json."""
    supported = set(CANDIDATE_MATRIX[model_id]["supported_warehouse_classes"])
    reports: list[dict[str, Any]] = []

    for rec in ref_data["recordings"]:
        video_path = Path(rec["video_path"])
        threshold = float(rec["threshold"])
        spec = _spec_for_model(model_id, threshold, roboflow_endpoint)
        detector = create_detector(spec)
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            detector.close()
            raise RuntimeError(f"Failed to open fixture video: {video_path}")

        per_class: dict[str, dict[str, int]] = {c: {"gt": 0, "tp": 0, "fp": 0, "fn": 0} for c in WAREHOUSE_CLASSES}
        small_object_misses: list[dict[str, Any]] = []
        spatial_matches = 0
        total_gt = 0
        unmatched_preds_total = 0
        frame_latencies_ms: list[float] = []

        try:
            for ref_frame in rec["frames"]:
                fidx = int(ref_frame["frame_index"])
                cap.set(cv2.CAP_PROP_POS_FRAMES, fidx)
                ok, bgr = cap.read()
                if not ok:
                    raise RuntimeError(f"Failed to read frame {fidx} from {video_path}")
                rgb = bgr_to_rgb(bgr)
                frame = FrameInput(
                    rgb=rgb,
                    width=rgb.shape[1],
                    height=rgb.shape[0],
                    frame_id=fidx,
                    source_us=round(float(ref_frame["seconds"]) * 1_000_000),
                    session_id=uuid4(),
                    stream_id=uuid4(),
                )
                raw = detector.predict(frame)
                frame_latencies_ms.append(raw.inference_ms)
                norm = normalize_boxes(raw.xyxy_px, frame.width, frame.height)
                preds = [
                    {
                        "label": raw.labels[i],
                        "confidence": float(raw.confidences[i]),
                        "xyxy": [float(v) for v in norm[i]],
                    }
                    for i in range(len(norm))
                    if float(raw.confidences[i]) >= threshold
                ]

                gt_objects = ref_frame["objects"]
                total_gt += len(gt_objects)
                matches, unmatched_preds = match_frame_bipartite(gt_objects, preds, iou_threshold=iou_threshold)
                unmatched_preds_total += len(unmatched_preds)

                for i, gt in enumerate(gt_objects):
                    lbl = gt["label"]
                    per_class[lbl]["gt"] += 1
                    if i in matches:
                        spatial_matches += 1
                        pred_idx, _ = matches[i]
                        if preds[pred_idx]["label"] == lbl:
                            per_class[lbl]["tp"] += 1
                        else:
                            per_class[lbl]["fn"] += 1
                    else:
                        per_class[lbl]["fn"] += 1
                        x1, y1, x2, y2 = gt["xyxy"]
                        small_object_misses.append(
                            {
                                "frame_index": fidx,
                                "object_id": gt["object_id"],
                                "label": lbl,
                                "rel_w": round(x2 - x1, 4),
                                "rel_h": round(y2 - y1, 4),
                                "visibility": gt["visibility"],
                            }
                        )

                for p_idx in unmatched_preds:
                    plbl = preds[p_idx]["label"]
                    if plbl in per_class:
                        per_class[plbl]["fp"] += 1
        finally:
            cap.release()
            model_version = detector.model_version
            detector.close()

        class_metrics: dict[str, Any] = {}
        for cls_name, counts in per_class.items():
            if cls_name not in supported:
                class_metrics[cls_name] = {
                    "supported": False,
                    "gt_count": counts["gt"],
                    "precision": None,
                    "recall": None,
                }
            else:
                tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
                prec = round(tp / (tp + fp), 4) if (tp + fp) > 0 else (1.0 if fn == 0 else 0.0)
                rec_val = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None
                class_metrics[cls_name] = {
                    "supported": True,
                    "gt_count": counts["gt"],
                    "tp": tp,
                    "fp": fp,
                    "fn": fn,
                    "precision": prec,
                    "recall": rec_val,
                }

        reports.append(
            {
                "recording_id": rec["id"],
                "split": "dev_crop" if rec["is_development_crop"] else ("val" if "real-camera" in rec["id"] else "dev"),
                "is_development_crop": rec["is_development_crop"],
                "video_sha256": _file_sha256(video_path),
                "threshold": threshold,
                "model_version": model_version,
                "annotated_frames": len(rec["frames"]),
                "total_gt_instances": total_gt,
                "spatial_matches_any_class": spatial_matches,
                "unmatched_predictions": unmatched_preds_total,
                "class_metrics": class_metrics,
                "missed_gt_instances": small_object_misses,
                "mean_frame_ms": round(statistics.mean(frame_latencies_ms), 3),
            }
        )
    return reports


def benchmark_latency_and_worker(
    model_id: str,
    video_path: Path,
    roboflow_endpoint: str,
    warmup: int = 20,
    count: int = 100,
) -> dict[str, Any]:
    """Measure cold load, detector-only warm latency, and VisionProcess worker throughput."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {video_path}")
    frames: list[FrameInput] = []
    sid, stid = uuid4(), uuid4()
    total_needed = warmup + count
    idx = 0
    while len(frames) < total_needed:
        ok, bgr = cap.read()
        if not ok:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            continue
        rgb = bgr_to_rgb(bgr)
        frames.append(
            FrameInput(
                rgb=rgb,
                width=rgb.shape[1],
                height=rgb.shape[0],
                frame_id=idx,
                source_us=idx * 200_000,
                session_id=sid,
                stream_id=stid,
                time_base=TimeBase.FILE_PTS,
            )
        )
        idx += 1
    cap.release()

    proc = psutil.Process()
    rss_before_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    spec = _spec_for_model(model_id, 0.25, roboflow_endpoint)
    t_load0 = time.perf_counter()
    detector = create_detector(spec)
    cold_load_ms = round((time.perf_counter() - t_load0) * 1000.0, 3)

    adapter_ms: list[float] = []
    server_ms: list[float] = []
    engine = VisionEngine(
        stream_id=stid,
        session_id=sid,
        detector=detector,
        display_threshold=0.25,
        enable_tracking=True,
        tracker_config=TrackerConfig(class_smoothing=(model_id == "warehouse-loco")),
    )
    engine_ms: list[float] = []

    try:
        for i, frame in enumerate(frames):
            t0 = time.perf_counter()
            res = engine.process_frame(frame)
            e_ms = (time.perf_counter() - t0) * 1000.0
            if i >= warmup:
                adapter_ms.append(res.prediction.inference_ms)
                engine_ms.append(e_ms)
                srv = getattr(detector, "last_server_ms", None)
                if isinstance(srv, (int, float)):
                    server_ms.append(float(srv))
        model_version = detector.model_version
    finally:
        engine.close()

    rss_after_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    # Production-shaped VisionProcess worker check on 10 frames.
    if model_id.startswith("roboflow:"):
        os.environ["FRAMEFLUX_ROBOFLOW_ENDPOINT"] = roboflow_endpoint
        os.environ["FRAMEFLUX_ROBOFLOW_TIMEOUT_S"] = "30.0"
    worker_frames = frames[warmup : warmup + 10]
    vp = VisionProcess()
    worker_latencies: list[float] = []
    t_w0 = time.perf_counter()
    try:
        load_opts: dict[str, Any] = {
            "model_id": model_id,
            "device": "cpu",
            "display_threshold": 0.25,
            "confidence_floor": 0.25,
            "stream_id": stid,
            "session_id": sid,
        }
        vp.call("load", load_opts, [], [])
        t_batch0 = time.perf_counter()
        for wf in worker_frames:
            tw0 = time.perf_counter()
            vp.call("frame", wf, 0.25)
            worker_latencies.append((time.perf_counter() - tw0) * 1000.0)
        worker_batch_s = time.perf_counter() - t_batch0
        vp.call("close", 0)
    finally:
        vp.kill()
    worker_total_s = time.perf_counter() - t_w0

    return {
        "model_id": model_id,
        "model_version": model_version,
        "input_dimensions": f"{frames[0].width}x{frames[0].height}",
        "batch_size": 1,
        "warmup": warmup,
        "sample_count": count,
        "cold_load_ms": cold_load_ms,
        "detector_ms": {
            "p50": _percentile(adapter_ms, 50),
            "p95": _percentile(adapter_ms, 95),
            "mean": round(statistics.mean(adapter_ms), 3),
            "fps": round(1000.0 / statistics.mean(adapter_ms), 3),
        },
        "server_ms": {
            "p50": _percentile(server_ms, 50),
            "p95": _percentile(server_ms, 95),
            "mean": round(statistics.mean(server_ms), 3) if server_ms else None,
        },
        "engine_pipeline_ms": {
            "p50": _percentile(engine_ms, 50),
            "p95": _percentile(engine_ms, 95),
            "mean": round(statistics.mean(engine_ms), 3),
            "fps": round(1000.0 / statistics.mean(engine_ms), 3),
        },
        "vision_process_worker_10frames": {
            "p50_ms": _percentile(worker_latencies, 50),
            "p95_ms": _percentile(worker_latencies, 95),
            "sustained_fps": round(len(worker_frames) / worker_batch_s, 3),
            "total_with_spawn_load_s": round(worker_total_s, 3),
        },
        "host_process_rss_mb": {"before": rss_before_mb, "after": rss_after_mb},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="C.3 warehouse detector comparison benchmark")
    parser.add_argument("--reference", type=Path, default=Path("benchmarks/warehouse_reference.json"))
    parser.add_argument("--splits", type=Path, default=Path("ml/datasets/manifests/splits.json"))
    parser.add_argument("--roboflow-endpoint", default="http://127.0.0.1:9003")
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--out", type=Path, default=Path(".models/warehouse/c3_detector_compare.json"))
    args = parser.parse_args()

    ref_data = json.loads(args.reference.read_text(encoding="utf-8"))
    splits_data = json.loads(args.splits.read_text(encoding="utf-8"))
    latency_video = Path(".models/warehouse/real-camera-026-0000.mp4")

    comparison: dict[str, Any] = {
        "milestone": "C.3",
        "evidence_scope": "development_and_validation_only_no_held_out_test",
        "split_manifest_version": splits_data["split_manifest_version"],
        "splits_sha256": _file_sha256(args.splits),
        "reference_sha256": _file_sha256(args.reference),
        "candidate_matrix": CANDIDATE_MATRIX,
        "candidates": {},
    }

    for model_id in ("mobilenet-ssd", "warehouse-loco", "roboflow:rfdetr-nano"):
        print(f"=== Benchmarking {model_id} ===", flush=True)
        accuracy = evaluate_reference_frames(model_id, ref_data, args.roboflow_endpoint)
        perf = benchmark_latency_and_worker(
            model_id,
            latency_video,
            args.roboflow_endpoint,
            warmup=args.warmup,
            count=args.count,
        )
        comparison["candidates"][model_id] = {
            "matrix": CANDIDATE_MATRIX[model_id],
            "reference_evaluation": accuracy,
            "performance": perf,
        }
        print(json.dumps(perf, indent=2), flush=True)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(comparison, indent=2) + "\n", encoding="utf-8")
    print(f"Saved report to {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
