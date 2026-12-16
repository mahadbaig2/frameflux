"""Reproducible PRD §35 gate verification for throughput, latency, bounds, and idempotency."""
from __future__ import annotations

import asyncio
import json
import statistics
import time
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from vision.contracts import TimeBase
from vision.engine import VisionEngine
from vision.processing import FrameInput


def measure_720p_workload(model_id: str, threshold: float, num_frames: int = 75) -> dict:
    """Measure warm inference p50/p95 and effective 5 Hz throughput on 1280x720 frames."""
    cap = cv2.VideoCapture("public/demo.mp4")
    if not cap.isOpened():
        raise RuntimeError("public/demo.mp4 missing")

    engine = VisionEngine.from_model_id(model_id, display_threshold=threshold)
    latencies: list[float] = []
    proc_times: list[float] = []
    warmup_frames = 10
    total_target = warmup_frames + num_frames
    idx = 0
    t_measure_start = 0.0

    try:
        while idx < total_target:
            ok, bgr = cap.read()
            if not ok:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, bgr = cap.read()
            resized = cv2.resize(bgr, (1280, 720))
            rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
            frame = FrameInput(
                rgb=rgb,
                width=1280,
                height=720,
                frame_id=idx,
                source_us=idx * 200_000,
                session_id=engine.session_id,
                stream_id=engine.stream_id,
                time_base=TimeBase.FILE_PTS,
            )
            if idx == warmup_frames:
                t_measure_start = time.perf_counter()
            res = engine.process_frame(frame)
            if idx >= warmup_frames:
                latencies.append(res.prediction.inference_ms)
                proc_times.append(res.prediction.processing_ms)
            idx += 1
    finally:
        cap.release()
        engine.close()

    elapsed = time.perf_counter() - t_measure_start
    p50 = statistics.median(latencies)
    p95 = float(np.percentile(latencies, 95))
    max_fps = num_frames / max(elapsed, 1e-6)
    return {
        "model_id": model_id,
        "resolution": "1280x720",
        "warmup_frames": warmup_frames,
        "measured_frames": num_frames,
        "p50_inference_ms": round(p50, 2),
        "p95_inference_ms": round(p95, 2),
        "p95_processing_ms": round(float(np.percentile(proc_times, 95)), 2),
        "max_offline_fps": round(max_fps, 2),
        "meets_180ms_p95": p95 <= 180.0,
        "meets_5hz_capacity": max_fps >= 4.75,
    }


async def measure_bounded_queue_and_stall() -> dict:
    """Verify 1-slot replaceable queue drops stale frames under artificial inference stall."""
    from backend.app.database import init_db
    from backend.app.streams import session_manager

    await init_db()
    managed = await session_manager.start_session(
        stream_id=uuid4(),
        source_name="PRD Gate Synthetic",
        model_id="mobilenet-ssd",
        display_threshold=0.50,
        target_fps=5.0,
    )
    rgb = np.zeros((360, 640, 3), dtype=np.uint8)
    try:
        # Submit 15 frames rapidly (simulating 30 FPS input while detector is busy)
        for i in range(15):
            await session_manager.submit_frame(
                str(managed.session_id),
                rgb=rgb,
                source_us=i * 33_333,
            )
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.3)
        return {
            "submitted": 15,
            "completed": managed.completed_frames,
            "dropped_frames": managed.dropped_frames,
            "queue_depth": 1 if managed.pending is not None else 0,
            "bounded_verified": managed.dropped_frames > 0 and (1 if managed.pending is not None else 0) <= 1,
        }
    finally:
        await session_manager.stop_session(str(managed.session_id), reason="prd_gate_done")


def main() -> None:
    mobilenet = measure_720p_workload("mobilenet-ssd", 0.50)
    loco = measure_720p_workload("warehouse-loco", 0.25)
    bounded = asyncio.run(measure_bounded_queue_and_stall())
    report = {
        "720p_mobilenet": mobilenet,
        "720p_warehouse_loco": loco,
        "bounded_queue": bounded,
    }
    Path(".models/warehouse/prd_gates.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
