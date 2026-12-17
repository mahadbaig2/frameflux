# FrameFlux Warehouse — Baseline Reconnaissance (`A.1`)

**Audit Date:** 2026-12-18
**Audited Spec Reference:** `3688c245ae8fb2224a31c216c846007d70c92b8a`
**Actual Checkout / `origin/dev` HEAD:** `7bb2f31c650693a6f38712e29c595a80a14099dc`

---

## 1. Git & Branch State

| Ref / State | Observed SHA | Notes |
|---|---|---|
| `origin/main` | `52ea847c9fcfc83fcffc5acbb0844907c6ab3bf8` | Initial Next.js scaffold |
| `origin/dev` | `7bb2f31c650693a6f38712e29c595a80a14099dc` | Latest intended `dev` baseline |
| `origin/staging` | `7bb2f31c650693a6f38712e29c595a80a14099dc` | Matches `dev` |
| `origin/production` | `7bb2f31c650693a6f38712e29c595a80a14099dc` | Matches `dev` |
| Local `HEAD` (`dev`) | `7bb2f31c650693a6f38712e29c595a80a14099dc` | Clean code diff; working tree has CRLF/LF-only unstaged diffs (`git diff -w --stat` = 0 code changes) preserved untouched |

### Delta Between Audited SHA (`3688c24`) and Actual HEAD (`7bb2f31`)

`git diff --stat 3688c24..7bb2f31` shows **only documentation changes** (`FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md`, +971 lines across 3 commits: `d793655`, `5d6abd8`, `7bb2f31`). No application code, ORM models, migrations, or tests changed between `3688c24` and `7bb2f31`.

---

## 2. Source & Module Inventory (Source-Verified)

- **Frontend (`app/`, `components/`, `lib/`, `types/`):**
  - Routes: `/` (`app/page.tsx`), `/monitor` (`app/monitor/page.tsx`), `/streams` (`app/streams/page.tsx`), `/events` (`app/events/page.tsx`), `/search` (`app/search/page.tsx`), `/assistant` (`app/assistant/page.tsx`), `/pipelines` (`app/pipelines/page.tsx`), `/settings` (`app/settings/page.tsx`), `/warehouse` (`app/warehouse/page.tsx`).
  - Typed API client: `lib/api.ts`; shared contracts: `types/contracts.ts`; layout shell: `components/layout/AppShell.tsx`.
  - Proxy (`next.config.ts`): `/api/v1/:path*` → `${FRAMEFLUX_API_ORIGIN ?? "http://127.0.0.1:8123"}/api/v1/:path*` (`proxyClientMaxBodySize = 101 MiB`).
- **Backend Control Plane (`backend/app/`):**
  - Entrypoint: `backend/app/main.py` (lifespan initializes DB, marks unstopped sessions `interrupted` with `api_restart`, prewarms default detector).
  - Routers (`backend/app/api/__init__.py`): `health.py` (`/health/live`, `/health/ready`, `/metrics`, `/metrics/prometheus`), `sources.py` (`/sources`, `/uploads`), `sessions.py` (`/sources/{id}/sessions`, `/sessions/{id}`, `/grant`, `/media`, `/frame`, WS `/live`), `events.py` (`/events`), `evidence.py` (`/evidence`, `/search`, `/assistant`), `pipelines.py` (`/models`, `/pipelines`, `/rules`), `warehouse.py` (`/warehouse/scans`, `/warehouse/movements`).
  - Streams & Workers (`backend/app/streams/`): `worker.py` (`SessionManager`, `ManagedSession`), `process.py` (`VisionProcess` spawn child), `native.py` (`Camera` LiveKit `rtc.VideoStream` subscriber).
  - Memory & Automation: `backend/app/memory/embeddings.py`, `backend/app/memory/retention.py`, `backend/app/automation/dispatcher.py`.
- **Database & Migrations (`backend/app/database/`, `backend/migrations/`):**
  - ORM (`models.py`): `VideoSource`, `StreamSession`, `SessionMedia`, `TemporalEvent`, `WarehouseScan`, `EventEvidence`, `PipelinePreset`, `AutomationRule`.
  - Migrations: `e405ea7bfb14_initial_schema.py` → `b067e3fd77c2_session_media.py` → `d182a20f91c4_warehouse_scans.py`.
- **Vision Engine (`vision/`):**
  - `contracts/schemas.py`, `processing/frame.py`, `detection/adapters.py` (`MobileNetSSDAdapter`, `RFDETRNanoAdapter`), `detection/warehouse.py` (`WarehouseDetector` ONNX `warehouse-loco`), `tracking/session_tracker.py` (`SessionTracker` + `ByteTrackTracker`), `events/temporal_engine.py` (`TemporalEventEngine`), `engine/pipeline.py` (`VisionEngine`), `cli.py`.
- **Benchmarks & CI:**
  - `benchmarks/`: `warehouse_assets.py`, `warehouse_tracks.py`, `warehouse_workflow.py`, `warehouse_eval.py`, `warehouse_reference.json`, `prd_gates.py`, `retrieval_eval.py`, `run_benchmarks.py`, `soak.py`, `detectors.py`.
  - `.github/workflows/ci.yml`, `docker-compose.yml`.

---

## 3. Real Workflow Traces (Source-Verified)

### 3.1 Recorded-File Workflow (Two Active Paths)

```mermaid
flowchart LR
  U["POST /api/v1/uploads"] --> S["POST /api/v1/sources/{id}/sessions"]
  S -->|"Path A: Server Decoder"| M["POST /sessions/{id}/media (kind=file)"]
  M --> VP["VisionProcess._serve(op='file'/'position')"]
  S -->|"Path B: Browser Canvas JPEG"| F["POST /sessions/{id}/frame"]
  VP --> VE["VisionEngine.process_frame"]
  F --> VE
  VE --> ST["SessionTracker.update"] --> TE["TemporalEventEngine.update"]
  TE --> DB["TemporalEvent + EventEvidence"]
  DB --> SR["POST /api/v1/search & GET /uploads/{id}"]
```

1. **Upload:** `sources.py:upload_video` (`POST /api/v1/uploads`) streams multipart file to `.data/uploads/{upload_id}.mp4` (max 100 MiB) and returns `upload_id`.
2. **Session Start:** `sessions.py:start_session` (`POST /api/v1/sources/{source_id}/sessions`) calls `SessionManager.start_session()`, spawns `VisionProcess` (`process.py`), loads `VisionEngine.from_model_id()` with source `zones`/`lines`, and persists `StreamSession`.
3. **Decode & Frame Selection (varies by mode):**
   - **Server-side file decoder (`warehouse_workflow.py` / `/media`):** `sessions.py:attach_media` (`POST /sessions/{id}/media`, `kind="file"`) records `SessionMedia` (1-hour expiry) and spawns `SessionManager.consume()`. Browser/client sends `{"position": sec}` over WebSocket `/sessions/{id}/live`; `VisionProcess._serve(op="position")` seeks/grabs via `cv2.VideoCapture`, converts `BGR -> RGB`, computes `stamp = round(index * 1e6 / fps)` (`TimeBase.FILE_PTS`), and calls `VisionEngine.process_frame()`.
   - **Browser Canvas fallback (`app/monitor/page.tsx`):** Extracts `<video>` frames to `<canvas>` JPEG (max 640px) and sends `POST /api/v1/sessions/{id}/frame?mode=sync`, hitting `sessions.py:ingest_frame()` → `SessionManager.process_frame_sync()` → `VisionProcess.call("frame", ...)`.
4. **Detection, Tracking & Temporal Events:** `VisionEngine.process_frame()` runs `DetectorAdapter.predict()` → `SessionTracker.update()` (`ByteTrackTracker` + class smoothing for `warehouse-loco`) → `TemporalEventEngine.update()` (tentative/visible/missing/lost/interrupted + zone/line transitions).
5. **Persistence & Evidence:** `SessionManager._persist_events()` writes `TemporalEvent` rows (idempotent `idempotency_key`) and, when `save_evidence=True`, saves JPEG keyframes + `ff-spatial-hsv-v1` 64-dim embeddings to `EventEvidence`.
6. **Search & Playback:** `evidence.py:hybrid_search()` queries `TemporalEvent` + `EventEvidence`; `sources.py:get_upload()` serves byte-range MP4s (`206 Partial Content`) for replay.

### 3.2 Warehouse SKU Search Workflow

1. **Scan Import:** `app/warehouse/page.tsx` (`saveScan` / `importLog`) or `benchmarks/warehouse_workflow.py` sends CSV (`scan_id,sku,unit_id,entry_event_id`) to `warehouse.py:import_scans` (`POST /api/v1/warehouse/scans`). Validates `entry_event_id` is a covered `object_entered_zone` with non-null `track_id`; persists `WarehouseScan` (idempotent on exact repeat, `409` on conflict).
2. **Movement Lookup:** `POST /api/v1/warehouse/movements` (`warehouse.py:search_movements`) parses SKU via `sku_from_question()`, joins `WarehouseScan` → anchor `TemporalEvent`, and calls `find_movement()`. `find_movement()` scans subsequent events in the same `session_id` + `track_id`, stopping on `STOP` events, gaps, competing scans, origin re-entry, or `event.object_class != anchor.object_class`, and returns `(departure, arrival)` when `from_zone_id` exit is followed by `to_zone_id` entry.
3. **Clip Playback:** Returns `clip: {url: "/api/v1/uploads/{upload_id}", start_s: max(0, departed_s - 2), end_s: arrived_s + 3}` from `SessionMedia`. `EvidenceClip` in `app/warehouse/page.tsx` seeks `<video>` to `start_s` and pauses at `end_s`.
4. **Simulated vs Real Inputs (Reported by prior work):** In `warehouse_workflow.py`, the video (`aisle-close.mp4`, 300×830 crop of synthetic TalTech `Camera1.mp4`) and zone events are produced by the real decoder/detector/tracker, while the `SKU47` CSV scan row is a **mocked operator scan**.

---

## 4. Warehouse P0 User Action & Golden Scenario Map

| P0 Capability / Scenario | Implementation Status | Source Reference or Explicit Gap |
|---|---|---|
| Recorded MP4 upload & playback (G1) | **Source-verified (partial)** | `sources.py:upload_video`, `sessions.py:attach_media`, `warehouse.py` (`SessionMedia` 1h expiry). **Gap:** no `recordings` table, no `capture_at` facility timezone mapping, no `declared_file_origin` clock. |
| RTSP camera ingest & reconnect (G2) | **Gap** | `sources.py` accepts `rtsp` URI string only; no `backend/app/streams/rtsp.py`, no MediaMTX service in `docker-compose.yml`, no FFmpeg archive segment recorder, no `coverage_intervals` table. |
| Event-independent periodic indexing (G1) | **Gap** | Frames are only persisted as `EventEvidence` when a `TemporalEvent` fires and `save_evidence=True`. No periodic scene sampler or `visual_segments` table. |
| Text-to-image semantic retrieval (G1/G3) | **Gap** | `embeddings.py` computes 64-dim HSV histograms only (no text encoder, no OpenCLIP/SigLIP). `evidence.py:hybrid_search` uses SQL `ilike` + optional `query_evidence_id` cosine similarity, not text-to-image vectors or `pgvector`. |
| Warehouse timezone & named zone search (G3) | **Gap** | No `search_jobs`, no facility timezone resolver (`[start, end)` UTC), no `G3` clarification on unknown zone in `/api/v1/search`. |
| Auth & camera permission isolation (G6) | **Gap** | Single-user local default (`owner_id="local-operator"`). No `users`, `camera_permissions`, or `audit_logs` tables; no auth middleware on `/api/v1/*` or `/uploads/{id}`. |
| Warehouse search workstation | **Source-verified (pilot)** | `app/warehouse/page.tsx` implements scan-backed SKU movement lookup and clip playback; `app/search/page.tsx` is basic keyword/evidence search. |

---

## 5. Specification Audit Reconciliation

All critical technical corrections in spec §2 are **source-verified** against `7bb2f31`:
- `evidence.py:hybrid_search` sums `1/(60 + rank_idx + 1) + max(0, best_sim)` over a SQL-truncated pool (`limit * 3`, min 60) rather than independent RRF lists.
- `EventEvidence.embedding_json` is a SQLAlchemy `JSON` column, not `pgvector`.
- `TemporalEvent` microsecond fields (`first_observed_us`, `last_observed_us`, `confirmation_us`) use `Integer` (32-bit signed max ~35.8 min in PostgreSQL).
- `evidence.py:grounded_assistant` is deterministic keyword matching over the latest 100 events with explicit mechanical-fault abstention—not an LLM.
