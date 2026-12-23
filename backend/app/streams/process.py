"""One supervised child with a single outstanding inference per session."""

from __future__ import annotations

import asyncio
import multiprocessing as mp
import threading
import time

import cv2

from vision.contracts import TimeBase
from vision.engine import VisionEngine
from vision.processing import FrameInput


def _child(pipe):
    asyncio.run(_serve(pipe))


async def _serve(pipe):
    engine = camera = video = None
    seq = 0
    try:
        while True:
            try:
                op, args = await asyncio.to_thread(pipe.recv)
            except EOFError:
                return
            try:
                if op == "load":
                    options, zones, lines = args
                    engine = VisionEngine.from_model_id(**options)
                    engine.event_engine.zones = zones or []
                    engine.event_engine.lines = lines or []
                    seq = 0
                    result = {
                        "model_version": engine.detector.model_version,
                        "tracker_config_hash": engine.tracker_config_hash,
                        "rule_config_hash": engine.rule_config_hash,
                        "detector_release_id": engine.detector_release_id,
                    }
                elif op == "reset_session":
                    sid = args[0] if args else None
                    result = engine.reset_session(sid)
                elif op == "close":
                    if camera:
                        await camera.close()
                        camera = None
                    if video:
                        video.release()
                        video = None
                    result = engine.event_engine.close_session(args[0])
                    engine.close()
                    engine = None
                elif op == "join":
                    from .native import Camera

                    camera = Camera(args[0])
                    await camera.join(*args[1:])
                    result = True
                elif op == "file":
                    video = cv2.VideoCapture(args[0])
                    fps = video.get(cv2.CAP_PROP_FPS)
                    if not video.isOpened() or fps <= 0:
                        raise ValueError("Video unavailable")
                    result = fps
                elif op == "frame":
                    frame, engine.display_threshold = args
                    result = await asyncio.to_thread(engine.process_frame, frame)
                elif op in ("live", "position"):
                    if op == "live":
                        item = await camera.next_frame()
                        if item is None:
                            pipe.send((True, None))
                            continue
                        stamp, rgb, received = item
                        base = TimeBase.LIVE_RELATIVE
                    else:
                        received = time.monotonic()
                        index = int(args[0] * fps)
                        current = int(video.get(cv2.CAP_PROP_POS_FRAMES))
                        if current > index:
                            pipe.send((True, None))
                            continue
                        if index - current > fps:
                            video.set(cv2.CAP_PROP_POS_FRAMES, index)
                        else:
                            for _ in range(index - current):
                                video.grab()
                        ok, bgr = video.read()
                        if not ok:
                            pipe.send((True, None))
                            continue
                        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                        stamp = round(index * 1e6 / fps)
                        base = TimeBase.FILE_PTS
                    seq += 1
                    frame = FrameInput(
                        rgb, rgb.shape[1], rgb.shape[0], seq, stamp, engine.session_id, engine.stream_id, base
                    )
                    output = await asyncio.to_thread(engine.process_frame, frame)
                    counters = (camera.received, camera.skipped, camera.dropped, camera.latest.qsize()) if camera else None
                    result = (
                        output,
                        rgb if args[-1] and output.events else None,
                        counters,
                        (time.monotonic() - received) * 1000,
                    )
                else:
                    raise ValueError("Unknown worker operation")
                pipe.send((True, result))
            except Exception as exc:
                pipe.send((False, f"{type(exc).__name__}: {exc}"))
    finally:
        if camera:
            await camera.close()
        if video:
            video.release()
        if engine:
            engine.close()


class VisionProcess:
    def __init__(self):
        ctx = mp.get_context("spawn")
        self.pipe, child = ctx.Pipe()
        self.process = ctx.Process(target=_child, args=(child,), daemon=True)
        self.process.start()
        child.close()
        self.lock = threading.Lock()

    def call(self, op, *args):
        with self.lock:
            try:
                self.pipe.send((op, args))
                if not self.pipe.poll(60 if op == "load" else 12):
                    raise TimeoutError(f"Worker timeout during {op}")
                ok, result = self.pipe.recv()
                if not ok:
                    raise RuntimeError(result)
                return result
            except (OSError, EOFError, TimeoutError) as exc:
                self.kill()
                raise RuntimeError("Vision worker stopped or timed out") from exc

    def kill(self):
        self.pipe.close()
        if self.process.is_alive():
            self.process.kill()
        self.process.join(timeout=2)
