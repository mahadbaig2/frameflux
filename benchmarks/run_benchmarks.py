"""Reproducible fixed-rate vs motion-aware adaptive sampling benchmark on public/demo.mp4."""
from __future__ import annotations

import statistics
import time
from uuid import uuid4

import cv2
import numpy as np

from vision.contracts import TimeBase
from vision.engine import VisionEngine
from vision.processing import FrameInput, bgr_to_rgb


def run_policy(policy: str, target_fps: float, max_frames: int = 300) -> dict[str, float | int | str]:
    cap = cv2.VideoCapture("public/demo.mp4")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    engine = VisionEngine.from_model_id("mobilenet-ssd", device="cpu", display_threshold=0.50)
    stream_id = uuid4()
    session_id = uuid4()
    engine.stream_id = stream_id
    engine.session_id = session_id

    sample_interval_us = int(1_000_000 / target_fps) if target_fps > 0 else 0
    next_sample_us = 0
    prev_gray: np.ndarray | None = None
    last_analyzed_us = -10_000_000

    analyzed = 0
    events_count = 0
    proc_times: list[float] = []
    idx = 0

    try:
        while idx < max_frames:
            ok, bgr = cap.read()
            if not ok:
                break
            source_us = round((idx / src_fps) * 1_000_000)
            due = sample_interval_us == 0 or source_us >= next_sample_us
            if due and policy == "motion-adaptive":
                gray = cv2.resize(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), (160, 90))
                motion = float(np.mean(cv2.absdiff(gray, prev_gray))) if prev_gray is not None else 99.0
                prev_gray = gray
                # Skip low-motion frames unless 1.0s exploration heartbeat is due
                if motion < 3.5 and (source_us - last_analyzed_us) < 1_000_000:
                    idx += 1
                    continue

            if not due:
                idx += 1
                continue
            if sample_interval_us > 0:
                next_sample_us = source_us + sample_interval_us

            last_analyzed_us = source_us
            rgb = bgr_to_rgb(bgr)
            res = engine.process_frame(
                FrameInput(
                    rgb=rgb,
                    width=width,
                    height=height,
                    frame_id=idx,
                    source_us=source_us,
                    session_id=session_id,
                    stream_id=stream_id,
                    time_base=TimeBase.FILE_PTS,
                )
            )
            analyzed += 1
            events_count += len(res.events)
            proc_times.append(res.prediction.processing_ms)
            idx += 1
    finally:
        cap.release()
        engine.close()

    total_compute_ms = sum(proc_times)
    p95_ms = sorted(proc_times)[min(len(proc_times) - 1, int(len(proc_times) * 0.95))] if proc_times else 0.0
    return {
        "policy": policy,
        "target_fps": target_fps,
        "analyzed_frames": analyzed,
        "events": events_count,
        "total_compute_ms": round(total_compute_ms, 1),
        "mean_ms": round(statistics.mean(proc_times), 2) if proc_times else 0.0,
        "p95_ms": round(p95_ms, 2),
    }


if __name__ == "__main__":
    t0 = time.perf_counter()
    results = [
        run_policy("fixed", 5.0),
        run_policy("fixed", 10.0),
        run_policy("motion-adaptive", 10.0),
    ]
    for r in results:
        print(r)
    print(f"Benchmark completed in {time.perf_counter() - t0:.2f}s")
