"""Standalone CLI for processing local video files with FrameFlux VisionEngine."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from uuid import uuid4

import cv2

from vision.contracts import TimeBase
from vision.engine import VisionEngine
from vision.processing import FrameInput, bgr_to_rgb


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m vision",
        description="FrameFlux standalone video intelligence CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    proc = sub.add_parser("process", help="Process a local video file")
    proc.add_argument("--input", required=True, help="Path to local video file (e.g. public/demo.mp4)")
    proc.add_argument("--model", default="rfdetr-nano", choices=["rfdetr-nano", "mobilenet-ssd"])
    proc.add_argument("--device", default="cpu", help="Target device (cpu or cuda)")
    proc.add_argument("--threshold", type=float, default=0.50, help="Display confidence threshold [0.05..0.95]")
    proc.add_argument("--fps", type=float, default=5.0, help="Target sampling rate in Hz (0 = every frame)")
    proc.add_argument("--max-frames", type=int, default=0, help="Optional cap on analyzed frames (0 = all)")
    proc.add_argument("--no-tracking", action="store_true", help="Disable ByteTrack association")
    proc.add_argument("--json-out", type=str, default="", help="Write predictions and events JSON to path")
    proc.add_argument("--annotated-out", type=str, default="", help="Write annotated MP4 video to path")
    proc.add_argument("--benchmark", action="store_true", help="Print latency and throughput summary")
    return parser.parse_args(argv)


def run_process(args: argparse.Namespace) -> int:
    video_path = Path(args.input)
    if not video_path.exists():
        print(f"Error: input file not found: {video_path}", file=sys.stderr)
        return 1

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"Error: unable to open video: {video_path}", file=sys.stderr)
        return 1

    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    engine = VisionEngine.from_model_id(
        model_id=args.model,
        device=args.device,
        display_threshold=args.threshold,
        enable_tracking=not args.no_tracking,
    )

    writer: cv2.VideoWriter | None = None
    if args.annotated_out:
        out_path = Path(args.annotated_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(out_path), fourcc, src_fps, (width, height))

    predictions_out: list[dict] = []
    events_out: list[dict] = []
    infer_times: list[float] = []
    proc_times: list[float] = []
    det_counts: list[int] = []

    sample_interval_us = int(1_000_000 / args.fps) if args.fps > 0 else 0
    next_sample_us = 0
    frame_idx = 0
    analyzed = 0
    stream_id = uuid4()
    session_id = uuid4()
    engine.stream_id = stream_id
    engine.session_id = session_id

    try:
        while True:
            ok, bgr = cap.read()
            if not ok:
                break
            source_us = round((frame_idx / src_fps) * 1_000_000)
            if sample_interval_us > 0 and source_us < next_sample_us:
                frame_idx += 1
                continue
            if sample_interval_us > 0:
                next_sample_us = source_us + sample_interval_us

            rgb = bgr_to_rgb(bgr)
            frame_in = FrameInput(
                rgb=rgb,
                width=width,
                height=height,
                frame_id=frame_idx,
                source_us=source_us,
                session_id=session_id,
                stream_id=stream_id,
                time_base=TimeBase.FILE_PTS,
            )
            res = engine.process_frame(frame_in)
            analyzed += 1
            infer_times.append(res.prediction.inference_ms)
            proc_times.append(res.prediction.processing_ms)
            det_counts.append(len(res.prediction.objects))

            if args.json_out:
                predictions_out.append(res.prediction.model_dump(mode="json"))
                events_out.extend(ev.model_dump(mode="json") for ev in res.events)

            if writer is not None:
                annotated = bgr.copy()
                for obj in res.prediction.objects:
                    x1 = int(obj.xyxy[0] * width)
                    y1 = int(obj.xyxy[1] * height)
                    x2 = int(obj.xyxy[2] * width)
                    y2 = int(obj.xyxy[3] * height)
                    cv2.rectangle(annotated, (x1, y1), (x2, y2), (190, 241, 89), 2)
                    tag = f"{obj.label} {obj.track_id or '-'} {int(obj.confidence * 100)}%"
                    cv2.putText(annotated, tag, (x1, max(14, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (190, 241, 89), 1)
                writer.write(annotated)

            frame_idx += 1
            if args.max_frames > 0 and analyzed >= args.max_frames:
                break
    finally:
        cap.release()
        if writer is not None:
            writer.release()
        engine.close()

    if args.json_out:
        out_file = Path(args.json_out)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "model": args.model,
            "device": engine.detector.device,
            "model_version": engine.detector.model_version,
            "analyzed_frames": analyzed,
            "predictions": predictions_out,
            "events": events_out,
        }
        out_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    if args.benchmark or not args.json_out:
        if infer_times:
            sorted_inf = sorted(infer_times)
            sorted_proc = sorted(proc_times)
            p50_inf = statistics.median(sorted_inf)
            p95_inf = sorted_inf[min(len(sorted_inf) - 1, int(len(sorted_inf) * 0.95))]
            p50_proc = statistics.median(sorted_proc)
            p95_proc = sorted_proc[min(len(sorted_proc) - 1, int(len(sorted_proc) * 0.95))]
            mean_proc = statistics.mean(proc_times)
            print(
                f"model={args.model} device={engine.detector.device} version={engine.detector.model_version} "
                f"frames={analyzed} mean_infer_ms={statistics.mean(infer_times):.2f} p50_infer_ms={p50_inf:.2f} "
                f"p95_infer_ms={p95_inf:.2f} mean_proc_ms={mean_proc:.2f} p50_proc_ms={p50_proc:.2f} "
                f"p95_proc_ms={p95_proc:.2f} max_fps={1000.0 / max(mean_proc, 0.01):.1f} "
                f"mean_dets={statistics.mean(det_counts):.2f}"
            )
        else:
            print("No frames analyzed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.command == "process":
        return run_process(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
