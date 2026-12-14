# FrameFlux

Single-user local video monitor. The included demo starts automatically after setup.
Open a browser-compatible video or choose **Use webcam** and grant camera permission.
The monitor draws detected tracks, reports recent processing time and estimated inference FPS,
and lets you change the sampling rate and confidence threshold. Event history supports filtering,
JSON export and deletion. Selecting an available timestamp seeks the current video and starts a fresh session.

## Setup

Use Linux with Node 24, npm, Python 3.12, uv, Bash, curl and OpenCV's system libraries
(libGL and GLib). Use a Chromium browser with H.264 playback. From the repository root run

```sh
npm ci
uv venv --python 3.12 .venv
uv pip sync requirements.txt
.venv/bin/python fetch_assets.py
bash run.sh
```

Open http://localhost:3000 on the same machine. The launcher verifies assets,
starts FastAPI on loopback port 8123 and runs Next.js on loopback port 3000.
Ctrl+C stops the launcher. For production-mode local testing, stop development,
run `npm run build`, then `bash run.sh start`. Running Next.js alone omits detection.

## Verification

```sh
npm run lint
.venv/bin/python -m unittest
npm run build
```

Tests exercise the actual model and ByteTrack on consecutive demo frames plus
occlusion and loss transitions. To smoke-test manually, wait for labeled boxes,
pause, open history, reload and check the records remain. Try a local video and
seek. Test camera permissions and disconnect with a real device. Stop camera
returns to the demo. Entering history pauses processing and releases the camera.

## Implementation and limits

This first build uses a smaller local stack than the target in [PRD.md](PRD.md).
The browser plays original video, samples a maximum 640-pixel JPEG and waits for
each response before sending another frame. Next proxies requests to a single
Python worker. OpenCV MobileNet SSD recognizes 20 VOC classes. ByteTrack associates
detections and a confirmed track triggers an appearance. Two seconds without a
visible match triggers loss at the last visible offset. Threshold changes can
cause visibility changes. Gaps over 1.5 seconds clear the visible set.
Frame times are browser playback offsets. Boxes expire after 300 ms on files
and 500 ms on cameras, so low sampling rates can produce intermittent boxes.
Processing time includes server decode and tracking. It excludes network latency.

Run only on a trusted local machine. There is no login or tenant isolation.
If accessed remotely, JPEG frames and filenames go to the machine running Python.
No audio is requested and sampled frames are not written to disk. SQLite keeps
the latest 500 event rows including source names in events.sqlite across restarts.
Use Clear all to delete history. Disable query logging in any additional proxy.
The default launcher suppresses API access logs. A browser refresh cannot restore a
local file handle. Demo playback loops and creates new events on each pass.

The detector is a CPU baseline. RF-DETR evaluation, LiveKit, PostgreSQL,
multi-user security, retained evidence, search and the full PRD performance
and recovery gates remain future work.

## Local assets

[MobileNet SSD](https://github.com/chuanqi305/MobileNet-SSD) and the
[ImageAI traffic example](https://github.com/OlafenwaMoses/ImageAI/tree/master/data-videos)
are downloaded separately with SHA-256 verification. The clip bears a WildFilmsIndia
watermark. The repository excludes downloaded assets. Verify media and weight
rights before redistribution or public use. Use only authorized video.
