# Known Limitations

## Milestone 1

One local session and one API process per database. The LiveKit node address
may need updating after a WSL restart. Testing used synthetic camera input.
LiveKit video requires a working server and a reachable media interface.
A media failure can interrupt coverage while local playback continues.
Uploads have no per-owner authorization. Expired upload cleanup runs on the
next upload. The CPU model selection and measured limits are in BENCHMARKS.md.

## Historical Phase 0 Baseline Limitations
1. **Transport overhead:** Browser extracts frames to `<canvas>`, encodes JPEG, and sends sequential HTTP POST requests (`/vision/frame`).
2. **Blocking inference:** `vision.py` runs `cv2.dnn` synchronously inside the FastAPI async route handler, blocking the event loop during inference.
3. **Detector accuracy:** MobileNet SSD (Caffe, 20 VOC classes, 300×300 input) has limited recall on small/occluded objects compared to modern DETR detectors.
4. **Temporal state:** Only basic `Appeared` / `Lost sight` transitions exist with no confirmation window, no zone/line geometry, and no coverage-gap tracking.
5. **Persistence:** SQLite (`events.sqlite`) is capped at 500 rows with no migrations, no visual evidence, and no semantic search.
6. **Single-file structure:** `app/page.tsx` (617 lines) and `vision.py` (104 lines) couple UI, transport, inference, tracking, and persistence.
7. **Environment constraints:** Local machine has no NVIDIA GPU, no Docker, and no PostgreSQL server installed; CPU-first paths and local fallbacks are required.
