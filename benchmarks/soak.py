"""Run from repo root with local LiveKit, psutil and websockets. No physical devices."""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import httpx
import numpy as np
import psutil
import websockets
from livekit import rtc


async def run():
    root = Path(".models") / f"soak-{int(time.time())}"
    root.mkdir()
    print(root, flush=True)
    env = {**os.environ, "FRAMEFLUX_DATABASE_URL": f"sqlite+aiosqlite:///{root.as_posix()}/test.db"}
    service = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8124",
            "--ws",
            "wsproto",
            "--no-access-log",
        ],
        env=env,
        stderr=(root / "api.log").open("w"),
    )
    room = rtc.Room()
    try:
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8124/api/v1/", timeout=80) as api:
            for _ in range(90):
                if service.poll() is not None:
                    raise RuntimeError("Isolated service exited")
                try:
                    src = (
                        (await api.post("sources", json={"name": "720p synthetic", "source_type": "webcam"}))
                        .raise_for_status()
                        .json()
                    )
                    break
                except httpx.ConnectError:
                    await asyncio.sleep(1)
            started = (
                (await api.post(f"sources/{src['id']}/sessions", json={"fps": 5, "time_base": "live_relative"}))
                .raise_for_status()
                .json()
            )
            path = "sessions/" + started["session_id"]
            grant = (await api.post(path + "/grant")).raise_for_status().json()
            await room.connect(grant["url"], grant["token"])
            video = rtc.VideoSource(1280, 720)
            track = rtc.LocalVideoTrack.create_video_track("synthetic", video)
            pub = await room.local_participant.publish_track(
                track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_CAMERA, simulcast=False)
            )
            async with websockets.connect("ws://127.0.0.1:8124" + started["ws_path"]) as ws:
                (await api.post(path + "/media", json={"kind": "live", "track_sid": pub.sid})).raise_for_status()
                latency, ages, rows = [], [], []

                async def receive():
                    async for packet in ws:
                        msg = json.loads(packet)
                        if msg.get("type") == "prediction":
                            latency.append(msg["inference_ms"])
                            ages.append(msg["worker_age_ms"])

                reader = asyncio.create_task(receive())
                cap = cv2.VideoCapture("public/demo.mp4")
                t0 = time.monotonic()
                report = 0
                sequence = 0
                process = psutil.Process(service.pid)
                duration = int(os.getenv("SOAK_SECONDS", "3600"))
                try:
                    while True:
                        elapsed = time.monotonic() - t0
                        if elapsed >= report:
                            await ws.send("ping")
                            state = (await api.get(path)).raise_for_status().json()
                            if elapsed > 20 and len(latency) == rows[-1]["completed"]:
                                raise RuntimeError("No predictions in last interval")
                            rss = [p.memory_info().rss for p in [process, *process.children(recursive=True)]]
                            row = dict(
                                seconds=round(elapsed, 2),
                                completed=len(latency),
                                rss=sum(rss),
                                processes=rss,
                                received=state["received_frames"],
                                dropped=state["dropped_frames"],
                                sent=sequence,
                            )
                            rows.append(row)
                            with (root / "samples.jsonl").open("a") as log:
                                print(json.dumps(row), file=log)
                            report += 10
                            if elapsed >= duration:
                                break
                        ok, image = cap.read()
                        if not ok:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            ok, image = cap.read()
                        rgb = cv2.cvtColor(cv2.resize(image, (1280, 720)), cv2.COLOR_BGR2RGB)
                        video.capture_frame(rtc.VideoFrame(1280, 720, rtc.VideoBufferType.RGB24, rgb.tobytes()))
                        sequence += 1
                        await asyncio.sleep(max(0, t0 + sequence / 30 - time.monotonic()))
                    result = dict(
                        seconds=elapsed,
                        fps=len(latency) / elapsed,
                        inference=np.percentile(latency, [50, 95]).tolist(),
                        worker_age=np.percentile(ages, [50, 95]).tolist(),
                    )
                    if duration >= 3600:
                        medians = [
                            float(np.median([r["rss"] for r in rows if start <= r["seconds"] < start + 300]))
                            for start in (600, 3300)
                        ]
                        result.update(medians=medians, growth=medians[1] / medians[0] - 1)
                    (root / "summary.json").write_text(json.dumps(result, indent=2))
                    print(result)
                finally:
                    reader.cancel()
                    cap.release()
                    await api.delete(path)
    finally:
        await room.disconnect()
        service.terminate()
        service.wait(timeout=10)


if __name__ == "__main__":
    asyncio.run(run())
