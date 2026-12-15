"""Replay a warehouse recording at five samples per second and export track observations."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from vision.engine import VisionEngine
from vision.processing import FrameInput


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", default=".models/warehouse/Camera1.mp4")
    parser.add_argument("--result", default=".models/warehouse/tracks.json")
    parser.add_argument("--model", default="warehouse-loco")
    parser.add_argument("--threshold", type=float, default=0.25)
    args = parser.parse_args()
    cap = cv2.VideoCapture(args.video)
    if not 0.05 <= args.threshold <= 0.95:
        parser.error("threshold must be between 0.05 and 0.95")
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {args.video}")
    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        cap.release()
        raise RuntimeError("Video frame rate unavailable")
    engine = VisionEngine.from_model_id(args.model, display_threshold=args.threshold)
    frames = []
    due = 0.0
    idx = 0
    start = perf_counter()
    try:
        while cap.grab():
            if idx / fps + 1e-6 >= due:
                ok, bgr = cap.retrieve()
                if not ok:
                    raise RuntimeError(f"Decode failed at frame {idx}")
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                frame = FrameInput(rgb, rgb.shape[1], rgb.shape[0], idx, round(idx * 1e6 / fps),
                                   engine.session_id, engine.stream_id)
                pred = engine.process_frame(frame).prediction
                frames.append({"seconds": idx/fps, "inference_ms": pred.inference_ms,
                               "objects": [o.model_dump(mode="json") for o in pred.objects]})
                due += 0.2
            idx += 1
    finally:
        cap.release()
        engine.close()
    if not frames:
        raise RuntimeError("No decoded frames")
    report = {"sampled": len(frames), "elapsed_s": round(perf_counter()-start, 2),
              "model": args.model, "model_version": pred.model_version,
              "p95_ms": float(np.percentile([frame["inference_ms"] for frame in frames], 95)),
              "frames": frames}
    Path(args.result).write_text(json.dumps(report, indent=2))
    print({key: value for key, value in report.items() if key != "frames"})


if __name__ == "__main__":
    main()
