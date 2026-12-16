# FrameFlux Implementation Status

**Last updated:** 2026-12-16  
**Current branch:** `dev`  
**Baseline commit:** `00185fadf85a9fc971753f8fbc0a39c4e38e0dcb`  
**Current phase:** Warehouse Milestone 3 (released & verified) + PRD Phases 4–8 core capabilities implemented and tested.

## 1. Phase Summary

| Phase | Name | Status | Notes |
|---|---|---|---|
| Phase 0 | Research and Baseline Validation | Accepted | Baseline reproduced, tested, benchmarked, and upstream compatibility verified |
| Phase 1 | Vision engine | Verified (CPU) | `warehouse-loco` & `mobilenet-ssd` pass 720p ≤180ms p95 & ≥4.75 FPS (`prd_gates.py`). `rfdetr-nano` blocked on Windows `torch\lib\shm.dll` |
| Phase 2 | Native streaming | Verified (local) | Bounded 1-slot queue verified (`prd_gates.py`); LiveKit/WebSocket paths implemented. Physical camera & glass-to-overlay marker latency blocked/pending |
| Phase 3 / Milestone 3 | Warehouse MVP | Accepted (recorded pilot) | Class-flip fix, `TemporalEventEngine` propagation, `warehouse_eval.py`, `warehouse_workflow.py` + browser SKU47 clip replay verified. 1-hr LiveKit soak pending |
| Phase 4 | Persistent Visual Memory | Verified (SQLite) | Keyframes, bounded clips (`retain_event_clip`), `ff-spatial-hsv-v1` embeddings, expiry sweep, orphan reconciliation tested (`test_memory_and_search.py`). Live `pgvector` pending |
| Phase 5 | Grounded Warehouse Search | Verified (50-query) | Hybrid RRF search, exact SKU movement lookup, forklift fault abstention, 50-query eval (`Recall@5=1.0`, `MRR=0.90`, `abstention=1.0`) |
| Phase 6 | Adaptive Inference | Verified (Negative Result) | `run_benchmarks.py` showed <20% savings on continuous traffic; fixed 5 Hz retained |
| Phase 7 | Platform Expansion | Verified (local) | Signed HMAC-SHA256 webhooks with SSRF protection & retries (`test_automation.py`), Prometheus `/api/v1/metrics/prometheus`. Live RTSP/MediaMTX deferred |
| Phase 8 | Engineering Report | Implemented | `docs/PHASE8_ENGINEERING_REPORT.md` published with reproducible commands & honest limits |

## 2. Historical Phase 0 traceability (superseded by the phase summary)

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
- Docker Desktop with WSL 2 and local LiveKit. SQLite is the tested default.
- **Node.js / npm:** `v26.5.1` / `11.17.0` (via `npm.cmd`)
- **Python (`.venv`):** `3.12.16`
- **Key Frontend:** `next@16.5.1`, `react@19.3.1`, `tailwindcss@4.3.3`, `lucide-react@^1.91.0`, `typescript@^5`
- **Key Python:** `fastapi==0.168.1`, `uvicorn==0.57.0`, `opencv-python==4.12.0.88`, `supervision==0.33.3`, `trackers==2.7.1`, `av==19.1.0`, `numpy==2.2.6`, `pydantic==2.14.4`

## 4. Current Startup Commands

- **Verify assets:** `.venv\Scripts\python.exe fetch_assets.py`
- **Backend:** `.venv\Scripts\uvicorn.exe backend.app.main:app --host 127.0.0.1 --port 8123 --no-access-log`
- **Frontend:** `npm.cmd run dev -- -H 127.0.0.1`
- **Tests:** `.venv\Scripts\python.exe -m pytest -v`
- **Lint & Typecheck & Build:** `npm.cmd run lint`, `npx.cmd tsc --noEmit`, `npm.cmd run build`

## 5. Remaining validation

Use a labeled, rights-cleared clip for IDF1, transition quality and coordinate
alignment. Measure glass-to-overlay latency using clock markers on a real
camera. Repeat timed runs and the one-hour soak. Compare an isolated inference
server if available. GPU measurements remain unavailable on this host.
