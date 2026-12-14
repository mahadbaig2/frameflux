# FrameFlux Implementation Status

**Last updated:** 2026-12-15  
**Current branch:** `dev`  
**Baseline commit:** `00185fadf85a9fc971753f8fbc0a39c4e38e0dcb`  
**Current phase:** Phases 0–3 Completed (Functional & Browser-Verified MVP); Phases 4–7 Core Implemented; Phase 6 Adaptive Benchmark Recorded

## 1. Phase Summary

| Phase | Name | Status | Notes |
|---|---|---|---|
| Phase 0 | Research and Baseline Validation | Completed | Baseline reproduced, tested, benchmarked, and upstream compatibility verified |
| Phase 1 | Computer Vision Engine | Completed (CPU fallback) | `vision/` package, contracts, normalization, `SessionTracker`, `TemporalEventEngine`, CLI, 14/14 pytest, ruff clean. `RFDETRNano` adapter implemented; runtime blocked on Windows `torch\lib\shm.dll` (`WinError 126`) |
| Phase 2 | Real-Time Media and Streaming | Completed (WS/HTTP + LiveKit grant) | Bounded 1-slot replaceable queue, executor-offloaded inference, WebSocket `/live`, LiveKit grant endpoint (LiveKit SFU unconfigured locally; WS/HTTP fallback verified) |
| Phase 3 | Functional MVP and Persistence | Completed & Browser-Verified | FastAPI `/api/v1/*`, SQLAlchemy 2 + Alembic migrations, 8-route dark-first Next.js UI, Canvas overlays, Zone & Line editor, 18/18 pytest, 3/3 Playwright E2E |
| Phase 4 | Persistent Visual Memory | Partially Implemented | Keyframe evidence capture, quota enforcement, private file serving, cascade deletion implemented; clip extraction & pgvector embeddings deferred |
| Phase 5 | Semantic Video Intelligence | Partially Implemented | Hybrid SQL/text search (`/api/v1/search`) and grounded assistant (`/api/v1/assistant`) with citations & abstention implemented; VLM/vector recall eval deferred |
| Phase 6 | Adaptive Inference and Performance | Measured (Negative Result on traffic) | `benchmarks/run_benchmarks.py` compared fixed 5/10 Hz vs motion-adaptive 10 Hz; continuous traffic prevented frame skipping |
| Phase 7 | Platform Expansion | Partially Implemented | Model catalog, pipeline presets, automation rules CRUD, `/api/v1/metrics` implemented; live RTSP/RTMP ingest & Prometheus deferred |
| Phase 8 | Machine Learning Research | Not Started | Deferred pending labeled multi-scene corpus |

## 2. Requirements Traceability Matrix

| PRD ID | Requirement | Target Module(s) | Current Status | Verification Evidence |
|---|---|---|---|---|
| F1 | Register named source, settings, lifecycle, start/stop session | `backend/`, `app/` | Prototype (single active source in `app/page.tsx`) | Baseline UI runs on `http://127.0.0.1:3000` |
| F2 | Preview webcam or play accepted file, supply decoded frames to Python | `app/`, `vision/` | Prototype (HTTP JPEG sampling in `app/page.tsx`) | `demo.mp4` playback & inference verified |
| F3 | Select frames, detect classes, track IDs within session | `vision.py` → `vision/` | Prototype (MobileNet SSD + ByteTrack) | `test_vision.py` (2/2 tests pass) |
| F4 | Draw optional labels, boxes, scores, IDs over original media | `app/page.tsx` → `components/video/` | Prototype (DOM boxes) | Baseline UI inspected; Canvas overlay planned |
| F5 | Confirm appearance and visibility loss across time, persist & page history | `vision.py` (`events.sqlite`) → `backend/` | Prototype (SQLite 500-row cap, basic Appeared/Lost sight) | `test_occlusion_and_loss` passes |
| F6 | Show input/effective FPS, latency, health; validate threshold & rate | `app/page.tsx`, `backend/` | Prototype (basic ms & FPS display) | Measured baseline: 65.72 ms mean on i7-1265U |
| F7 | Retain approved evidence, retrieve by time/content/source, cite results | `backend/app/memory/`, `semantic/` | Not Started | — |
| F8 | Configure pipelines and event actions per source | `backend/app/automation/`, `app/pipelines/` | Not Started | — |

## 3. Current Environment & Dependency Versions

- **OS:** Windows (host)
- **CPU:** 12th Gen Intel(R) Core(TM) i7-1265U (10 cores, 12 logical processors)
- **RAM:** 31.44 GB
- **GPU:** None (`nvidia-smi` unavailable)
- **Disk:** C: 167.36 GB free, D: 157.13 GB free
- **Docker / PostgreSQL / FFmpeg / uv:** Not installed on host PATH
- **Node.js / npm:** `v26.5.1` / `11.17.0` (via `npm.cmd`)
- **Python (`.venv`):** `3.12.16`
- **Key Frontend:** `next@16.5.1`, `react@19.3.1`, `tailwindcss@4.3.3`, `lucide-react@^1.91.0`, `typescript@^5`
- **Key Python:** `fastapi==0.168.1`, `uvicorn==0.57.0`, `opencv-python==4.12.0.88`, `supervision==0.33.3`, `trackers==2.7.1`, `av==19.1.0`, `numpy==2.2.6`, `pydantic==2.14.4`

## 4. Current Startup Commands

- **Verify assets:** `.venv\Scripts\python.exe fetch_assets.py`
- **Backend:** `.venv\Scripts\uvicorn.exe vision:app --host 127.0.0.1 --port 8123 --no-access-log`
- **Frontend:** `npm.cmd run dev -- -H 127.0.0.1`
- **Tests:** `.venv\Scripts\python.exe -m unittest -v`
- **Lint & Typecheck & Build:** `npm.cmd run lint`, `npx.cmd tsc --noEmit`, `npm.cmd run build`

## 5. External Blockers & Hardware Constraints

- No NVIDIA GPU on local machine (CPU-only execution path is mandatory and primary).
- Docker, PostgreSQL, and LiveKit server binaries are not currently installed on host PATH (will document exact requirements and provide SQLite/in-memory or local binary fallback paths where Docker/Postgres are absent, while keeping PostgreSQL + pgvector + LiveKit configurations production-ready).
- Chrome remote debugging (`DevToolsActivePort`) is not enabled on the host browser profile; Playwright with installed Chrome (`C:\Program Files\Google\Chrome\Application\chrome.exe`) will be used for automated browser verification.

## 6. Next Implementation Task

Begin **Phase 1 — Computer Vision Engine**:
1. Extract standalone `vision/` package with versioned detection contracts (`contracts/`), frame normalization, and `ByteTrackTracker` session wrapper.
2. Evaluate native `rfdetr` (`RFDETRNano`, Apache-2.0) and ONNX Runtime against the MobileNet SSD baseline on `public/demo.mp4`.
3. Implement `python -m vision process` CLI and comprehensive synthetic + real-model unit tests.
