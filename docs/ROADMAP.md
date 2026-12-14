# FrameFlux Development Roadmap

This roadmap tracks execution of the 47-section `PRD.md` across Phases 0–8.

## Phase 0: Research and Baseline Validation (Completed)
- Reproduce existing Next.js + FastAPI + MobileNet SSD + ByteTrack prototype.
- Verify asset checksums (`fetch_assets.py`), unit tests (`test_vision.py`), ESLint, TypeScript, and Next.js production build.
- Record baseline CPU benchmarks on `public/demo.mp4` and machine hardware profile.
- Revalidate upstream dependency compatibility (`rfdetr`, `supervision`, `trackers`, `inference`, `livekit`, `onnxruntime`).

## Phase 1: Computer Vision Engine
- Extract application-independent `vision/` package (`detection/`, `tracking/`, `processing/`, `contracts/`, `cli.py`).
- Define versioned detection/event schemas shared across Python and TypeScript.
- Implement frame normalization (RGB/BGR, rotation, letterboxing reversal, bbox clipping) with synthetic tests.
- Evaluate `RFDETRNano` (PyTorch CPU / ONNX Runtime) vs MobileNet SSD baseline on identical `public/demo.mp4` frames.
- Implement `python -m vision process` CLI supporting file input, model selection, confidence, sampling rate, tracking, JSON export, and benchmark mode.

## Phase 2: Real-Time Media and Streaming
- Implement bounded frame processing (`latest-frame` replacement, monotonic timestamps, dropped-frame counters, non-blocking executor).
- Add authenticated WebSocket `/api/v1/sessions/{id}/live` for real-time predictions, tracks, metrics, heartbeats, and coverage gaps.
- Implement LiveKit room/token integration and Python video subscriber (with HTTP/WebSocket fallback clearly labeled when LiveKit server is not running locally).
- Preserve first-class prerecorded file playback with `requestVideoFrameCallback` / PTS alignment and seek-reset semantics.

## Phase 3: Functional MVP and Persistence
- Modularize `backend/` (FastAPI `/api/v1/*`, SQLAlchemy 2, Alembic migrations, health/readiness endpoints).
- Support PostgreSQL primary database (with local SQLite fallback for zero-dependency single-user local dev, and safe migration from `events.sqlite`).
- Implement dedicated temporal event engine (tentative → confirmed → missing → lost / interrupted state machine, polygon zones, counting lines, cooldowns, idempotency keys).
- Redesign Next.js frontend with dark-first precision developer UI, Canvas overlays, interactive zone/line editor, multi-screen navigation, and Playwright E2E suite.

## Phase 4: Persistent Visual Memory
- Private local evidence storage abstraction (`EventEvidence`, keyframes, bounded event clips).
- Sharpness/novelty/confidence keyframe selection and configurable retention/quota enforcement.
- Visual embeddings (CLIP/SigLIP) with pgvector/local vector index and deletion/expiry cascade tests.

## Phase 5: Semantic Video Intelligence
- Hybrid retrieval (SQL filters + full-text + vector similarity + reciprocal rank fusion).
- Evidence-grounded Video Assistant with explicit citation verification and abstention on missing evidence.
- Reproducible retrieval evaluation benchmark (`Recall@1/5/10`, `MRR`).

## Phase 6: Adaptive Inference and Performance
- Compare fixed-rate (1, 5, 10, 15 Hz) vs motion-aware, track-stability, and resource-pressure adaptive sampling.
- Evaluate ONNX Runtime optimization and multi-stream behavior against PRD §37 targets.

## Phase 7: Platform Expansion
- RTSP/RTMP/MediaMTX source configuration, additional CV module (e.g. pose/motion/OCR), pipeline preset editor, trigger-condition-action automation rules with signed webhooks, and Prometheus/observability metrics.

## Phase 8: Machine Learning Research
- Reproducible evaluation harness (`mAP`, `IDF1`, `HOTA`, event precision/recall), failure cohort analysis, and engineering case study.
