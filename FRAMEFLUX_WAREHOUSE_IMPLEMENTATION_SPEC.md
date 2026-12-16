# FrameFlux — Warehouse CCTV Search
## Product requirements & executable engineering implementation specification

**Revision:** 4.0 — 2026-12-17 (PKT)  
**Repository:** `mahadbaig2/frameflux`  
**Audited reference:** `3688c245ae8fb2224a31c216c846007d70c92b8a`  
**Audience:** Codex, engineering contributors, and Mahad (learning and technical ownership)  
**Status:** Approved product direction; proposed implementation design and acceptance targets, not completed work.

> This is the implementation authority for the warehouse pivot after reconciliation with the current checkout. The original PRD remains historical context. Existing working code must be retained wherever practical. Never equate a document, a mocked response or a successful build with a working feature.

## 0. How to execute this specification

**Revision 4 execution rule:** Section 20 is the authoritative cross-track scheduling and MLOps implementation contract; apply it together with Section 19. Section 19 defines mandatory synchronized ML research, Qwen-VL and MLOps work packages. Apply its cross-track gates alongside every A–K milestone; where an earlier section calls VLM optional, that refers only to the basic P0 retrieval tier, not the VLM-enabled release.

- Work from `dev` according to the repository's `AGENTS.md`; inspect branch rules before creating a feature branch. Do not commit directly to staging or production, force push, or change the default branch. Start by recording the current HEAD and comparing it with the audited SHA; if newer code exists, update the implementation map before doing any work.
- Execute milestones in dependency order. Each sub-milestone has a specific deliverable, files/interfaces to inspect or introduce, instructions and checks. Proposed file names are new targets, not claims that they exist. Prefer an equivalent existing module over duplicating it; document the actual path if different.
- Finish one sub-milestone, run its tests, record evidence, then proceed. A failed acceptance gate blocks its dependants. A hardware or dependency blocker must be recorded with a reproducible command, exact error and safe fallback; never mark it complete using mocks alone. Optional work may be deferred without blocking the core path.
- Preserve public legacy endpoints and data until their replacements pass regression tests. Do not delete existing modules or migrate production databases destructively. Use additive migrations, backup before changes and verify rollback on a disposable database. Existing branch and local working changes belong to the user.
- No mandatory hosted APIs or outbound video uploads. No silent fallback to a cloud endpoint. Use local libraries/services instead of building detector runtimes, trackers, streaming protocols or vector index algorithms from scratch.
- Commands below are proposed POSIX shell commands from repository root; Windows development should use WSL2 or equivalent PowerShell commands and Docker Desktop where appropriate. Resolve actual scripts, test paths and package versions during A. Do not paste placeholder paths, secrets, model names or version strings as if they were working values. No arbitrary dependency upgrades.
- After each milestone update `docs/IMPLEMENTATION_STATUS.md`, `docs/DECISIONS.md`, `docs/TESTING.md` and `docs/ROADMAP.md` as appropriate. Record `docs/warehouse/milestones/<id>.md` with commit, status, changed paths, design decision, inputs, exact commands, actual stdout/test totals, benchmark artifact paths, known failures and follow-up. Checkboxes only become complete with evidence.
- Learning deliverable: for each milestone explain (1) what data enters and exits, (2) the algorithm or protocol, (3) why the chosen library is appropriate, (4) one real trade-off and failure mode, (5) how to reproduce the experiment, and (6) how to explain the implementation in a technical interview. Include diagrams or sample traces where they clarify actual behavior. Do not hide important implementation details behind jargon.

## 1. Product definition and acceptance boundary

FrameFlux is a self-hosted natural language search and investigation layer for existing **warehouse CCTV**, not a generic video intelligence platform. An authorized operator enters a description of an object, activity, location or event and receives ranked video intervals with camera, capture time, playback, supporting keyframes and uncertainty. It does not replace a WMS, NVR or human investigator.

First customer profile: a single distribution facility with existing IP cameras; users are warehouse operations managers, loss-prevention staff and authorized incident investigators. Initial validation environment: one camera and rights-cleared recorded warehouse footage, then simulated RTSP, then a real camera. One deployment / one warehouse initially; multiple cameras later. UI uses warehouse terminology: loading bay, dispatch, staging, receiving, aisle, inventory, pallet, carton, forklift, truck. No personal identification, facial recognition, employee productivity scoring, cross-camera person re-identification, automatic disciplinary decisions, or claims that arbitrary incidents can always be found.

### 1.1 Search capabilities and evidence standards

| Query family | Example | Required supporting evidence | Release |
|---|---|---|---|
| Object / appearance | Yellow forklift; blue container | Relevant frame or object crop, timestamp | P0 |
| Spatial | Pallet in dispatch zone | Zone geometry and observed position, or clearly labeled semantic candidate | P0 |
| Time | White truck yesterday afternoon | Resolved facility time range and captured footage | P0 |
| Stationary / event-free | Carton sitting on shelf | Periodic scene index even without event | P0 |
| Movement | Forklift entered loading bay | Track observations and zone transition | P0 |
| Compound | Forklift carrying a pallet | Ordered evidence with relation verified or marked possible | P1 |
| Reference image | Find a similar blue tote | Same-space embedding similarity; no unique identity assertion | P1 |
| Business ID | What happened after SKU47 was scanned? | Explicit scan/track association and clip | P1 |
| Temporal incident | Boxes fell near aisle 3 | Ordered frames showing action; abstain if unclear | P1 experimental |
| Negative / unsupported | Confirm mechanical failure | Abstain absent relevant maintenance data | P0 policy |

P0 release means a local single-camera search pilot with recorded and RTSP input, reliable recording/time/coverage, semantic text search, playback, honest uncertainty and authorization before network exposure. P1 adds local temporal verification, investigations, reference images, business event integration and additional cameras. P2 adds vendor-specific archive integrations, scale and optional OCR. No generic pipeline marketplace or unrestricted automation in the operator navigation. Existing features can remain accessible to administrators until safely deprecated.

### 1.2 Golden end-to-end scenarios

- **G1:** Register camera `loading-bay-01`, ingest a 10–30 minute licensed warehouse recording, map media timestamps to a declared capture origin, index frames periodically, search `yellow forklift`, select correct held-out clip and play it with its capture time. No WMS data or LLM required.
- **G2:** Publish the same fixture through local RTSP. FrameFlux reconnects after a deliberate 30-second interruption, records a coverage gap, and returns results before/after it without pretending the gap was searchable.
- **G3:** Query `blue container in dispatch yesterday afternoon`; validate time in warehouse timezone, camera permissions, named zone resolution, independent visual and metadata candidate streams, grouped clips and citations. If the zone is unknown, show clarification rather than inventing one.
- **G4:** `forklift carrying a pallet` versus forklift merely parked beside a pallet. With no verifier, results are candidates; with a validated verifier, differentiate the relation and cite observed frames. No evidence = abstention, not a definitive negative.
- **G5:** Import a scan with a unique event ID and unit ID; associate it with a confirmed zone-entry event, replay duplicate import, retrieve timestamped movement for that unit; multiple plausible links remain ambiguous.
- **G6:** An operator without camera B permissions cannot discover its matches, thumbnails, clips, exports or metadata by manipulating IDs, search filters, live URLs or job IDs.

## 2. Baseline audit and evidence
Source: [pinned repository](https://github.com/mahadbaig2/frameflux/tree/3688c245ae8fb2224a31c216c846007d70c92b8a). Prior branch check found dev, staging and production at this SHA; main was initial scaffold. This is a static review of selected source bodies, module outlines, repository inventory and existing engineering reports, not an exhaustive line-by-line review or independently executed test suite. The first bulk scan hit a connector call limit; subsequent targeted reads covered core modules. Do not infer deployed status from branch names.

| Path | Actual baseline | Decision |
|---|---|---|
| `vision/detection/adapters.py` | DetectorAdapter, ModelSpecification, RawPredictions; MobileNet and RF-DETR adapters | Add Roboflow adapter behind same interface; retain baselines |
| `vision/detection/warehouse.py` | Warehouse detector module; reported LOCO ONNX evaluation | Retain as benchmark; review AGPL weights before commercial use |
| `vision/engine/pipeline.py` | VisionEngine, process_frame, session reset | Retain orchestration and normalized contracts |
| `vision/tracking/session_tracker.py` | ByteTrack session tracker, class resolution/smoothing | Retain; test occlusion, timestamps, ID switches |
| `vision/events/temporal_engine.py` | Track state, polygon/line geometry, class reconciliation, idempotent events | Retain; do not mistake geometric transitions for semantic actions |
| `backend/app/streams/native.py` | LiveKit RGB conversion, rotation, timestamp sampling, one-slot queue, timeout | Retain optional browser camera transport; add RTSP source |
| `backend/app/streams/process.py` | Isolated VisionProcess child and IPC | Retain isolation; evaluate worker lifecycle and IPC cost |
| `backend/app/streams/worker.py` | SessionManager, frame submission, event persistence, evidence, health broadcasts | Extend with recording-independent indexing and durable backfill |
| `backend/app/api/sources.py` | Source CRUD, upload validation and file access | Add secure RTSP credentials and connection test |
| `backend/app/api/sessions.py` | Session start/stop, LiveKit grant, media attachment, JPEG ingestion, WebSocket | Preserve compatibility; add durable camera lifecycle |
| `backend/app/database/models.py` | VideoSource, StreamSession, SessionMedia, TemporalEvent, WarehouseScan, EventEvidence, PipelinePreset, AutomationRule | Add recordings, coverage, searchable segments, observations, vector tables, investigations and users |
| `backend/app/memory/embeddings.py` | 64-dimensional L2-normalized quadrant HSV histograms; no text encoder | Preserve versioned legacy descriptor; add CLIP/SigLIP image/text encoders |
| `backend/app/memory/retention.py` | Expiry, orphan reconciliation, bounded clips | Extend retention to recordings, vector rows and saved evidence |
| `backend/app/api/evidence.py` | SQL OR keyword matching, bounded candidate pool, per-event evidence reads, optional image similarity; assistant keyword matching over latest 100 events | Replace retrieval core; keep legacy endpoints until migration complete |
| `backend/app/api/warehouse.py` | CSV scan import, SKU parsing and movement search | Preserve scan-backed workflow; add real WMS connector later |
| `backend/app/main.py` | FastAPI lifespan, interrupted-session cleanup, prewarm, shutdown, CORS | Retain; add auth and explicit service readiness |
| `backend/app/core/config.py` | SQLite default, local evidence/uploads, model/device settings, LiveKit | Extend typed config; secure production defaults |
| `app/search/page.tsx` | Basic search form, result cards and evidence management | Replace with primary search workstation |
| `app/monitor/page.tsx`, `app/events/Review.tsx`, `app/warehouse/page.tsx` | Existing monitor, review and warehouse workflows | Reuse tested playback and warehouse components after detailed implementation review |
| `docker-compose.yml` | PostgreSQL pgvector image and optional LiveKit only | Add complete local deployment incrementally |
| `.github/workflows/ci.yml` | Frontend lint/typecheck/build; Python dependencies/assets/ruff/migrations/pytest | Add integration and E2E gates; do not assume current CI success |

### Critical technical corrections
- Current search combines `1/(60+rank)` with raw positive cosine similarity, not two reciprocal ranks. Implement independent ranked lists and sum reciprocal ranks. SQL candidate truncation before visual ranking can exclude relevant evidence; query evidence ID is not text-to-image retrieval.
- Current `embedding_json` is JSON, not an indexed pgvector column. A pgvector Docker image alone does not establish vector search.
- Current assistant is deterministic and has a useful explicit mechanical-fault abstention policy. Preserve that policy; do not market it as an LLM or visual verifier.
- Event timestamps are session-relative microseconds and committed_at is database time. Add capture-time mapping, never use commit time as capture time. PostgreSQL 32-bit Integer microseconds can overflow after about 35.8 minutes; migrate relevant fields to BigInteger and test long sessions.
- Event-linked evidence alone cannot answer queries about stationary or previously unrecognized objects. Index periodic scene segments independently of events.
- Existing evidence endpoints and CORS are not a substitute for authorization. Review every media, search and export route before LAN exposure.

### Reported, not independently reproduced, results
See `docs/PHASE8_ENGINEERING_REPORT.md`, `docs/WAREHOUSE_VALIDATION.md`, `docs/IMPLEMENTATION_STATUS.md`. CPU i7-1265U: warehouse LOCO p95 68.68 ms, offline 17 FPS; MobileNet p95 49.37 ms. Class flips 6→0 on one real recording and 1→0 on simulated footage; detection spatial matches did not improve (7/12 real, 0/2 full-frame simulated, 3/8 crop). Retrieval benchmark 50 queries: Recall@1 .80, Recall@5 1.0, MRR .90, abstention 1.0, citation validity .88. These measure the existing narrow retrieval system, not arbitrary semantic search. SKU47 crop replay uses actual detector observations but mocked scan association; 4.42–11.21 s clip. Small distant pallets and >5 s occlusion remain failure modes. RF-DETR Windows DLL issue, live pgvector, physical camera latency, one-hour soak and adaptive sampling savings remain unresolved.

## 3. Architecture and decisions to lock before implementation

```mermaid
flowchart LR
  C[IP camera or file] --> M[MediaMTX / File adapter]
  M --> R[Archive recorder]
  M --> D[PyAV decoder]
  D --> Q[Bounded live queue]
  Q --> I[Local Roboflow detector]
  I --> T[Existing ByteTrack + events]
  D --> K[Periodic scene sampler]
  T --> K
  R --> B[Durable archive indexing]
  B --> K
  K --> E[Local image encoder]
  E --> P[(Postgres + pgvector)]
  T --> P
  R --> P
  U[Next.js] --> A[FastAPI auth and search job]
  A --> L[Validated query planner + local text encoder]
  L --> H[Independent candidate retrieval + RRF]
  P --> H
  H --> V[Optional local VLM verification]
  R --> V
  V --> A
  A --> U
```

**Write path:** always-on ingest, record, decode, sample, detect, track, produce events, encode, persist and reconcile coverage. **Read path:** authorize, parse scope, embed query, retrieve independent ranked lists, merge intervals, optionally verify, resolve media, return evidence. Do not put a model inference call or long video decode directly inside the FastAPI event loop.

| Decision | Initial implementation | Upgrade trigger |
|---|---|---|
| Media | MediaMTX proxy plus a FrameFlux-managed FFmpeg segment recorder; MP4 ingestion adapter | Existing NVR archive needs vendor support |
| Detector | Roboflow local server via adapter; existing MobileNet/warehouse detector as explicit baseline | Benchmark supports new model, licensing verified |
| Track/event | Existing session tracker and temporal engine | Measured ID switch/zone accuracy failure |
| Semantic encoder | One pinned CPU-compatible OpenCLIP checkpoint; benchmark small candidate before finalizing | Held-out relevance or throughput insufficient |
| Query parsing | Deterministic camera/time/zone resolver; text embedding for appearance | Local LLM demonstrably improves complex intent |
| Vector storage | Exact pgvector cosine, then HNSW only if needed | Measured query latency over corpus threshold |
| Job queue | Durable PostgreSQL leases using `FOR UPDATE SKIP LOCKED`; no new Redis dependency initially | Measured contention or throughput bottleneck |
| Clip storage | Local archive; no DB binary video | NVR integration or capacity demands object storage |
| Deployment | Docker Compose; Linux CPU first, optional GPU profile | Sustained load benchmark justifies new topology |
| Verification | Local VLM optional, bounded, explicitly experimental | Model passes hard-negative gate |

### 3.1 Milestone dependency graph

```mermaid
flowchart TD
 A[A: baseline] --> B[B: media and timestamps]
 B --> C[C: detector service]
 C --> D[D: tracks and events]
 B --> E[E: semantic memory]
 D --> E
 E --> F[F: hybrid search]
 F --> I[I: search workstation]
 F --> G[G: optional verification]
 D --> H[H: scan integration]
 F --> H
 I --> J[J: security and deployment]
 G --> J
 H --> J
 J --> K[K: pilot and scale]
```

G and H are P1 extensions; they may be explicitly deferred for P0. J security is mandatory before any LAN exposure; early local-only work must stay loopback/private. I starts with a minimal search/playback vertical slice after F; investigations are optional. Do not make P0 depend on an expensive VLM or real WMS access.

## 4. Cross-cutting technical contracts

### 4.1 Canonical time and coordinates

- `capture_at`: UTC aware timestamp, source clock quality `declared_file_origin`, `synchronized_camera`, `receiver_estimate` or `unknown`. Never substitute database `committed_at` for capture time. For a file, declared start + `(pts - origin_pts) * time_base`; if PTS absent, explicitly mark estimated; VFR must use actual PTS. For live without trustworthy capture clock, use receiver observation time and flag it; preserve RTP/PTS discontinuities as separate epochs. Store integer microseconds as BIGINT; do not use float epoch as stable key. NTP and timezone are deployment configuration. User input local time is resolved to a half-open UTC interval `[start,end)`; DST ambiguous/nonexistent times require explicit choice.
- `frame_seq`: monotonically increasing per stream epoch; `source_pts_us` relative to epoch; `recording_id` and `recording_offset_us` when mapped. `session_id`/`epoch_id` isolate tracker IDs. Never silently carry IDs across reconnects. Define end times exclusive.
- `bbox_xyxy`: normalized original upright frame coordinates `[x_min,y_min,x_max,y_max]`, range 0..1, positive area. Existing public pixel/center conventions remain unchanged through an adapter. Convert only at explicit boundaries; reverse model letterboxing exactly once; store original width/height and rotation. Use bottom-center or documented anchor for polygon occupancy; geometry revisions persist with events.
- All persisted model-derived records carry model ID/version, preprocessing version, source epoch, observation timestamp and provenance. A detection confidence is not a probability of a search match. Vector score, rank and verification status are different fields.

### 4.2 Proposed data model (additive migrations)

Keep existing `video_sources`, `stream_sessions`, `temporal_events`, `event_evidence`, `warehouse_scans` and other baseline tables. Verify actual names in ORM before migration. New logical tables (types abbreviated; names can be reconciled with existing code):

| Table | Columns and required constraints |
|---|---|
| `recordings` | UUID PK, source FK, epoch UUID, storage key (unique, private), capture_start/end timestamptz, origin PTS bigint, duration_us bigint, clock_quality, codec, width/height, byte_size bigint, SHA-256, status `writing/ready/failed/deleting/missing`, expires_at; CHECK end > start for ready rows; index source/start |
| `coverage_intervals` | UUID, source FK, epoch, kind `recorded/indexed`, start/end UTC, status `available/gap/partial`, reason, index version nullable; unique canonical interval key; never merge intervals across gap/epoch |
| `visual_segments` | UUID, recording FK, start/end offset_us bigint, capture_start/end UTC, index_version, state; unique (recording_id,start_offset_us,end_offset_us,index_version), positive duration; source/time indexed via FK or denormalized verified source ID |
| `visual_observations` | UUID, segment FK, session/epoch, track ID nullable, frame offset_us, capture_at, bbox normalized nullable, class nullable, detection score nullable, model version, image key nullable, kind `scene/crop/event`, unique stable observation key |
| `embedding_models` | model_key PK, checkpoint hash, dimension, norm, preprocess version, license record, active flag, created_at |
| `visual_vectors_v1` | observation FK + model_key composite PK, fixed `vector(N)` chosen after E1, source FK for filters if validated, created_at; non-null vector; no mixed embedding spaces |
| `index_jobs` | UUID, source/recording FK, idempotency key unique, pipeline version, status, attempt count, cursor_us, available_at, lease owner/token/expiry, error code, timestamps |
| `search_jobs` | UUID, owner FK, original query, validated plan JSON, index_version, status, progress stage, attempt, lease, result expiration, error, timestamps |
| `search_results` | job FK, rank, segment/candidate IDs, source FK, interval, evidence refs, match state, ranking explanation, verification version; unique job/rank |
| `warehouse_business_events` | source_system, external_event_id composite unique, event_type, event_time, received_at, zone/location, sku, unit_id, payload hash, ingestion identity |
| `warehouse_event_links` | business event FK, temporal event/track ref, status `proposed/confirmed/rejected`, association method, confirmer/time, audit reason; unique business-event/target pair |
| `investigations` / `saved_evidence` | owner, status, immutable source references, clip hash, note revisions, created_at; explicit retention/pinning policy |
| `users`, `camera_permissions`, `audit_logs` | role, password hash or external identity, permissions by source, actor/action/target/outcome/time; append-only audit semantics with retention |

Recording deletion must expire or mark dependent results unavailable, preserve audit metadata, and never leave a playable link to deleted data. Do not put credentials in `storage_key`, JSON logs or UI. Use server-generated storage keys, path containment checks and authenticated media endpoints. Retain old HSV descriptors during cutover; no attempt to convert HSV vectors into learned embeddings.

### 4.3 API contract (under existing `/api/v1`)

Maintain legacy search, source and session routes. Add versioned or distinct new routes instead of breaking current clients. All bodies Pydantic-validated; explicit 400/401/403/404/409/422/429/503 mapping, trace ID, sanitized error messages. 404 for inaccessible resources where revealing existence is unsafe. Final names can follow existing router conventions.

| Method/path | Contract |
|---|---|
| `POST /sources/{id}/connection-test` | Admin only; bounded test, returns sanitized codec/resolution/FPS/clock quality/error |
| `GET /sources/{id}/coverage?start=&end=` | Authorized source; recording and indexing intervals distinct |
| `POST /recordings/import` | Authorized upload/reference to prevalidated local file ID, declared origin, idempotency key; 202 |
| `POST /recordings/{id}/index` | Admin; schedule idempotent durable indexing job; 202 |
| `GET /recordings/{id}/playback` | Authenticated media or short-lived scoped URL, range support; no absolute filesystem path |
| `POST /search/jobs` | `{query, camera_ids?, start_at?, end_at?, zone_ids?, reference_image_id?, verify:false}`; validates limits, returns 202 `{job_id,status}` |
| `GET /search/jobs/{id}` | Owner-scoped `{status,stage,progress?,coverage,results?,error?}` |
| `POST /search/jobs/{id}/cancel` | Owner, idempotent, no results committed after cancellation |
| `POST /evidence/{id}/save` | Authorized immutable evidence reference; explicit retention handling |
| `POST /warehouse/business-events` | Authenticated integration, validates external ID, event time and zone; duplicate same payload returns prior result, conflicting duplicate 409 |
| `GET /health/live`, `GET /health/ready` | Liveness separate from dependency readiness; internal diagnostics never expose credentials |

Example job result (illustrative, not achieved detection):

```json
{
  "job_id": "uuid", "status": "completed", "index_version": "warehouse-v1",
  "resolved_scope": {"camera_ids": ["uuid"], "start_utc": "2026-12-16T07:00:00Z", "end_utc": "2026-12-16T13:00:00Z"},
  "coverage": {"recorded_seconds": 21600, "indexed_seconds": 19800, "gaps": [], "partial": true},
  "results": [{"id": "uuid", "camera_id": "uuid", "camera_name": "Loading Bay", "start_utc": "2026-12-16T09:32:08Z", "end_utc": "2026-12-16T09:32:32Z", "recording_id": "uuid", "playback_start_us": 128000000, "match_status": "candidate", "rank": 1, "evidence": [{"observation_id": "uuid", "capture_at": "2026-12-16T09:32:10Z", "kind": "crop", "bbox_xyxy": [0.2,0.3,0.6,0.8]}], "summary": "Forklift and pallet visible; carrying relation not verified."}]
}
```

Do not promise global completeness. `candidate`, `supported`, `possible`, `insufficient` describe evidence state; no fabricated percentages. Empty results with incomplete coverage explicitly report incompleteness.

## 5. Milestone A — Baseline and reproducibility (P0)

**Exit outcome:** a frozen reproducible comparison point, verified repository inventory, compatibility record, and test corpus manifest. No new product feature yet.

### A.1 Repository reconnaissance and freeze
- Inspect `AGENTS.md`, `PRD.md`, README, `docs/ARCHITECTURE.md`, `BENCHMARKS.md`, `DECISIONS.md`, `IMPLEMENTATION_STATUS.md`, `KNOWN_LIMITATIONS.md`, `PHASE8_ENGINEERING_REPORT.md`, `WAREHOUSE_VALIDATION.md`, `ROADMAP.md`, `TESTING.md`, all migrations, `package.json`, dependency files, CI, `vision/`, `backend/`, `benchmarks/`, `app/`, `lib/`, `components/` and actual tests. Build an inventory of routes → API client → backend handler → ORM/service; draw a real call graph for one uploaded recording and SKU search. Compare `main/dev/staging/production` refs without modifying them.
- Run `git status --short`, `git branch -avv`, `git log -5 --oneline`, `git rev-parse HEAD`, `git ls-files`, `git diff --stat`. Save commit IDs and local modifications; don't stash or discard user work. Create feature branch only under approved workflow.
- Create `docs/warehouse/baseline.md` with actual file map, routes, existing models, flags and which assertions are source-verified versus report-only. Add `docs/warehouse/compatibility.md`: OS, Python/Node/npm, Docker/Compose, FFmpeg/ffprobe, CPU/RAM/GPU, database version, model artifacts, license, checksum and startup requirements.
- Check: every P0 user action maps to an implementation or explicit gap; no unidentified failing baseline silently ignored.

### A.2 Reproduce build and tests
```bash
node --version; npm --version; python --version
ffmpeg -version; ffprobe -version
docker version; docker compose version
npm ci
npm run lint
npx tsc --noEmit
npm run build
python -m venv .venv
# activate venv for your OS, then:
python -m pip install -r requirements-dev.txt
python -m pip check
python fetch_assets.py
ruff check vision/ backend/
alembic heads
alembic upgrade head
pytest -q
```
- Run migrations against a fresh disposable DB and the existing default SQLite mode; use a temporary `FRAMEFLUX_DATABASE_URL` and evidence/upload directories, never real user data. Run PostgreSQL separately using existing compose service and isolated database. Record actual migration heads. If a required script differs, inspect project config and use actual command, not a fabricated success.
- Read package scripts and run existing Playwright suite (install browser only if necessary), warehouse replay and benchmark CLI after inspecting their `--help`. Capture original output with machine/environment IDs and asset hashes. Do not claim benchmark reproduction if unavailable. Record baseline model throughput separately from end-to-end pipeline throughput.
- Tests: baseline startup, uploaded MP4, source create, session, frame ingestion, event list, clip playback, SKU47 replay, duplicate import, no-result and cleanup. Use existing tests first; add smoke script only if no existing equivalent.

### A.3 Fixture and evaluation registry
- Add `tests/fixtures/warehouse/manifest.json` or existing fixture equivalent; do not commit restricted raw video. Each entry: asset ID, provenance/license, checksum, duration, resolution, camera angle, capture origin/timezone, annotations path, split, known limitations. Use public licensed or user-authorized footage, avoid identifying workers unnecessarily. Separate synthetic fixtures (for exact timestamp and boxes) from realistic footage (for ML).
- Build deterministic generated MP4 with visible timestamp/color markers at known seconds for alignment tests; use FFmpeg test source plus timestamp overlay, save generator script. Hold out recordings by camera/location/date before selecting models. Existing SKU47 simulated crop remains regression fixture, not independent ground truth for all warehouses.
- Deliver a matrix of 10 pilot queries immediately (object, attribute, zone, stationary, time, movement, false-positive relation, negative, gap, SKU) and later expand in K. Manually annotate start/end seconds, expected camera, visible facts and ambiguity. Avoid tuning against held-out labels.

**Gate A:** baseline report, recorded outputs, inventory and fixture registry committed; identified failures labeled; baseline regression tests pass or explicit blockers recorded with rationale. Never start a migration against the real database as a baseline test.
**Learn:** reproducible environments, semantic versioning, fixtures, train/validation leakage, benchmark variance, CI versus deployment.

## 6. Milestone B — CCTV ingestion, recording and accurate playback (P0)

**Depends on:** A. **Core rule:** media recording is independent of AI throughput; continuous video cannot be lost because a detector is slow.

### B.1 Add MediaMTX and simulated camera
- Inspect existing `docker-compose.yml` and network defaults. Add a pinned MediaMTX image/tag/digest, `infra/mediamtx/mediamtx.yml`, and a dev-only loopback RTSP port. Use documented configuration for the pinned version; start with one path `warehouse-test`, publisher source, internal reader/publisher credentials or isolated network. No broad anonymous production publishing. Keep existing optional LiveKit profile unchanged.
- Add `scripts/warehouse/publish_fixture.sh` taking manifest-approved file and local RTSP URL; use argument arrays, validate file, don't print credentials. For H.264 fixture use copy where supported; transcode incompatible source explicitly. Example manual smoke test:
```bash
docker compose up -d mediamtx
ffmpeg -re -stream_loop -1 -i "$FIXTURE_MP4" -an -c:v libx264 \
  -pix_fmt yuv420p -g 50 -f rtsp -rtsp_transport tcp \
  rtsp://127.0.0.1:8554/warehouse-test
# separate shell, configure local test auth if enabled
ffprobe -v error -rtsp_transport tcp -show_streams rtsp://127.0.0.1:8554/warehouse-test
```
- Inspect actual frame rate; GOP 50 in example is not a fixed two-second interval for every FPS. Do not loop a fixture in production or label repeated footage as original capture. Record replay clock as synthetic.
- Check: probe sees video codec/width/height; disconnect publisher, check status, reconnect without API restart. Store screenshot or logs. Simulated test proves integration only, not real hardware support.

### B.2 Source abstraction, credentials and lifecycle
- Inspect `backend/app/api/sources.py`, `backend/app/streams/native.py`, `process.py`, `worker.py` and existing frame contract. Add `backend/app/streams/rtsp.py` and `backend/app/media/contracts.py` (or equivalent). Define `FramePacket(source_id,epoch_id,seq,source_pts_us,capture_at,clock_quality,frame_rgb,width,height,rotation,received_monotonic)` and `FrameSource.open/read/close` boundary. Adapt file and LiveKit sources without breaking original path.
- Use PyAV/FFmpeg decode off event loop; explicitly choose TCP for initial RTSP, finite connect/read timeout and watchdog. Do not block API shutdown on a stuck decoder; isolate process and terminate after timeout. Read `frame.pts`/`time_base`, detect discontinuities, rotate once, convert RGB once. Reject invalid dimensions or malformed frames. Register source state `idle/connecting/running/reconnecting/offline/stopped` and last seen timestamps; one active worker per source guarded by process/DB coordination.
- Add admin connection-test route, typed source config with RTSP scheme, approved camera subnet/host allowlist, port policy, DNS resolution checks, secret reference rather than plain response. For MVP operator cannot supply arbitrary URL; admin enrollment validated, internal proxy paths generated by server. Explicitly restrict loopback, metadata and unrelated internal hosts except configured test allowlist. Redact userinfo in exception strings. Set bounded probe 10 s initial target, configurable.
- Reconnect with jittered exponential delay (1,2,4,8,16,30 s cap), reset after stable frames, new epoch after interruption; no busy loop. Cancellation stops decoder and recorder; restart reconciliation closes incomplete sessions. Add Prometheus counters for received, decoded, skipped, dropped, reconnects and last capture time.
- Tests `test_rtsp_source.py`: fake frame with PTS, VFR, clock reset, corrupt frame, no frames timeout, reconnect, duplicate start, cancellation; integration via MediaMTX live publisher. No unbounded queue. Verify no credential in API output/logs.

### B.3 Archive segment recorder
- Choose one owner of recording: initial FrameFlux FFmpeg recorder reads MediaMTX stream independent of AI worker; do not also enable duplicate MediaMTX recording. Introduce `backend/app/media/recorder.py`, `archive.py`, storage root `.data/recordings` configurable. Keep direct upload originals read-only.
- Segment target 60 s, stream copy for H.264 where possible, actual boundaries keyframe-dependent. For H.265 test browser transcode/remux path; do not claim playback compatibility from extension alone. Example smoke command with isolated temp directory and no real camera credentials:
```bash
ffmpeg -rtsp_transport tcp -i "$LOCAL_RTSP_URL" -map 0:v:0 -an \
  -c copy -f segment -segment_time 60 -reset_timestamps 1 "$TEMP_DIR/%06d.mp4"
```
- Production wrapper writes into a staging directory; only publish a segment after FFmpeg closes it and ffprobe confirms streams/duration, compute SHA-256, move atomically on same filesystem, then transactionally mark ready. Persist segment actual time mapping (receiver clock anchor plus media PTS/recording mapping), not merely filename or segment count. Use `ffprobe -v error -show_format -show_streams -of json "$CLIP"`; for exact tests inspect packet/frame timestamps. Crash leaves staging files for reconciliation, not playable records. Use safe names, fixed root, disk threshold and write failure state. Never delete source NVR recordings.
- Add migrations for recordings/coverage and convert existing session-relative microsecond fields to BigInteger where appropriate, including SQLAlchemy models; test values beyond 2,147,483,647. PostgreSQL alter on disposable DB; SQLite batch migration if needed. Back up; test upgrade/downgrade or document irreversible migration and restore procedure. Preserve existing rows and idempotency keys.
- Reconcile file/DB failures: ready DB row with missing file → missing, orphan staging → quarantine/cleanup after grace, failed write → gap, duplicate import → existing ID. For live archive, new recording row per segment; for file import store original asset and declared start. Never fabricate exact capture clock when unavailable.

### B.4 Time mapping, coverage and playback
- Add `backend/app/media/timestamps.py`, `coverage.py`, `playback.py`. Use rational timebase arithmetic (e.g. Fraction) to map source PTS to integer offsets; test nonzero origin and VFR. For live, establish shared recorder/inference clock mapping by verified PTS or anchor; if two connections cannot be reliably aligned, decode from finalized archive for searchable index and label live observations provisional. Do not assert frame-accurate mapping before verification.
- Persist distinct half-open intervals for recording and indexing; union adjacent compatible intervals, retain gaps and reasons. `GET /sources/{id}/coverage` intersects requested interval with intervals; calculate duration from union not sum overlapping rows. Mark live indexing lag, stale media and partial index separately. If no coverage, say unknown/unavailable rather than no event.
- Serve authorized range-capable MP4, or bounded clip generation using existing `memory/retention.py` extraction. For exact start, seek preceding keyframe and decode/re-encode requested interval when necessary; do not rely on stream-copy `-ss` for frame precision. Store actual clip start/end and origin recording. Return 416 for invalid range if applicable. Enforce path containment, file existence and read authorization; no static exposure of storage directory. Limit clip duration (initial 120 s), concurrency and disk use.
- Add player smoke in existing monitor/review route; show capture UTC converted to facility timezone, seek offset seconds, display gap states. Test known synthetic marker at 10, 70 and >2,200 seconds; compare extracted frame to expected, record observed seek error. Proposed recorded fixture alignment tolerance <= one source frame for decoded frame selection, <= 1 s for browser playback; live clock tolerance target <= 2 s only if clock method supports it, else show estimated.

### B.5 Durable index job foundation
- Add job migration and `backend/app/jobs/repository.py`, `worker.py`. Claim due jobs with transaction + `FOR UPDATE SKIP LOCKED` in Postgres; lease token, heartbeat, expiry, attempt count, checkpoint. Use idempotency key recording ID + pipeline version; transactional cursor advance only after persisted data; reclaim stale leases; reject stale worker completion via token. SQLite test path single worker only, no claim of equivalent concurrency.
- Keep live latest-frame queue size 1 or configured bounded limit; archive job scans from last committed offset and never silently drops scheduled frames. Backoff retries (max 3 initial), dead/failed state, explicit cancellation and resume. Add worker CLI and signal shutdown. No Redis yet. Test killed worker mid-transaction, restart, two concurrent claimers, duplicate request, cancel and retry.

**Gate B:** one uploaded file and one simulated RTSP source; persisted playable archive, timestamp mapping, recorded coverage and deliberate outage; process restart leaves no false coverage; long microsecond test passes; no leaked credentials. Real camera validation tracked separately. Test actual media, not just mocked decoder.
**Learn:** RTSP/RTP vs codecs, GOP, PTS/DTS, VFR, stream copy vs transcode, asynchronous IO, process supervision, leases and at-least-once execution.

## 7. Milestone C — Self-hosted Roboflow detector integration (P0)

**Depends on:** A, B for live integration. Model smoke may run in parallel with B. No model switch until benchmark and license decision.

### C.1 Bring up the isolated inference service
- Read official Roboflow self-hosted server documentation and selected model's license. On dev machine use a separate venv for CLI (avoid destabilizing main Python dependencies); documented example `pip install inference-cli` then `inference server start --port 9001`. Pin CLI and image digest after successful spike; Docker required for CLI server. For actual Compose use selected CPU image/version verified from docs/registry; no guessed image tags. Record architecture, model cache mount and resource limits; server binds loopback or internal Docker network only. Do not expose its default unauthenticated endpoints to warehouse LAN. Disable unneeded arbitrary workflow execution/custom Python where supported.
- Inspect local `http://127.0.0.1:9001/docs` and `/openapi.json` to confirm supported model route and schema. `inference_sdk.InferenceHTTPClient(api_url="http://127.0.0.1:9001")` explicitly; optional key for private models supplied through secret env only. Pin `inference-sdk` in separate requirements group after verifying main dependency resolution. Never use default hosted URL. Add local endpoint allowlist and reject redirects/external endpoints. Use trusted model IDs only.
- Smoke script `scripts/warehouse/smoke_roboflow.py`: takes local fixture JPEG, configured model ID, device; makes one request, saves sanitized raw JSON, elapsed ms, server/model version. Try chosen permissively licensed baseline first (e.g. RF-DETR Nano if supported); inspect returned class names, not assumed forklift/pallet support. If warehouse fine-tuned model needed, select with documented dataset/weights license; existing LOCO AGPL review required before commercial deployment. Do not invent a Roboflow Universe model ID.
- Provision model weights with network allowed only for authorized download; then isolate outbound network and rerun local inference. If license/metadata check fails offline, document it, do not promise air-gap; use already-approved locally available baseline if necessary. Record file hashes and actual traffic verification. Engine open-source license does not grant commercial rights to every model or dataset.

### C.2 Implement adapter with stable output contract
- Inspect `vision/detection/adapters.py`, `vision/detection/warehouse.py`, `vision/engine/pipeline.py`, normalized prediction contracts and model registry. Add `RoboflowInferenceAdapter(DetectorAdapter)` in separate module or existing factory style. Implement `load(spec)`, `predict(frame)`, `close()`, properties `model_id`, `model_version`, `device`; expose capabilities honestly. No change to ByteTrack interface or temporal engine.
- `load`: validate configured base URL, model ID, timeout, class map, pinned version; warmup fixture only when configured; failure raises existing adapter error type, never silently choose another model. `predict`: convert input format expected by SDK, use memory/temporary file only as necessary; no permanent frame copy; return normalized existing `RawPredictions`. Map Roboflow center x/y/width/height to xyxy, clamp, reject zero/NaN boxes or scores, resolve class labels to stable class IDs, preserve actual source frame dimensions. Verify whether SDK resizes internally; don't double-unletterbox. `close`: release resources. Run blocking network call in vision process or bounded worker, not event loop.
- Add settings `FRAMEFLUX_DETECTOR_BACKEND=legacy|roboflow`, local endpoint, model ID, timeout, max in-flight (1 initially), model registry/license metadata. Preserve `mobilenet-ssd` baseline. Explicit UI/admin diagnostics for backend, version and failure; local fallback requires intentional config and logs, never hides error. Avoid adding new parallel model wrappers if current factory can be extended.
- Test adapter using recorded response fixture: center conversion, image edges, missing field, unknown class, empty prediction, invalid JSON, timeout, connection refused, non-local URL rejected, SDK output version mismatch. Test same frame through real server and existing `VisionEngine` end-to-end; one marker bbox aligns after resize/rotation.

### C.3 Warehouse detector benchmark and model choice
- Benchmark legacy MobileNet, current warehouse model (only where license permits), and Roboflow candidate on identical held-out annotated frames. Use same source resolution, confidence policy documented and threshold tuned on validation split only. Warm up 20 calls, time >=100 representative frames where feasible, report p50/p95, throughput, CPU/RAM, decode vs encode vs network vs inference overhead, per-class precision/recall, mAP@.5 and .5:.95 if label set adequate, small-object recall and false positives.
- Add `benchmarks/warehouse_detector_compare.py` or extend existing detector benchmarks. Output CSV/JSON, model/version/license, dataset hash, config and per-frame predictions for audit. Measure full frame vs crop/tiling separately; avoid claiming crop improves all footage. If using tiling via existing library, map boxes back to source coordinates and dedup via NMS; report extra CPU/latency. Do not train a model until measured domain gap warrants it.
- Select default based on warehouse class coverage, relevant recall, p95 and license. Proposed one-camera target 2 FPS sustained with detector + other indexing overhead; if RF-DETR CPU fails, retain approved baseline and optimize or use smaller model. Record model selection ADR and explicit unknown classes. Test detector only as detector, not arbitrary prompt understanding.

**Gate C:** local server called by real adapter, normalized predictions consumed by existing pipeline, benchmark and license record, no mandatory hosted inference, offline status documented. Legacy regression green. A real model invocation is required; mock integration alone cannot pass.
**Learn:** HTTP model serving, preprocessing, detector classes, bounding boxes, model licenses, latency decomposition and domain adaptation.

## 8. Milestone D — Tracking, warehouse geometry and temporal intelligence (P0)

**Depends on:** B, C. **Outcome:** stable per-camera tracks and reproducible warehouse movement events with supporting observations.

### D.1 Preserve and characterize the tracker
- Inspect `vision/tracking/session_tracker.py`, `vision/events/temporal_engine.py`, `vision/engine/pipeline.py`, existing contract types and tracker tests. Trace raw detector output → normalized detection → ByteTrack → smoothed class → temporal event → worker persistence. Record actual units, thresholds, tracker library version, missed-frame policy and track ID construction.
- Reuse ByteTrack; do not implement a Kalman filter or Hungarian assignment independently. Maintain one tracker per camera epoch. Set tracker timing based on actual sampled FPS and elapsed timestamp; if tracker assumes fixed frames, choose fixed sampling initially and document discontinuity behavior. Reset on clock reset, source switch or reconnect; do not bridge an unknown gap as continuous observation.
- Test stable moving forklift, two overlapping pallets, one-frame miss, long occlusion, class flicker, out-of-order frame, duplicate frame and camera restart. Use synthetic detections for contract tests and real labeled sequences for accuracy. Confirm class smoothing does not conceal actual class error. Track ID must include source/session/epoch context; not a global asset identifier.
- Add benchmark comparing raw vs smoothed class switches, ID switches, fragmentation, IDF1 and HOTA using a tested evaluator (e.g. TrackEval after compatibility check), with per-clip label counts. Existing reports about class flips are not proof of improved tracking accuracy.

### D.2 Warehouse zone editor and geometry revisions
- Extend existing polygon/line rules, do not duplicate geometry algorithm. Add persisted source-scoped zone revisions (`zone_id`, source, name, normalized polygon, kind, revision, enabled, created_at). Categories: receiving, staging, aisle, loading bay, dispatch, emergency exit. Allow same human-readable name on different cameras but resolve with source context. Validate >=3 distinct polygon points, coordinates in range, nonzero area, no self-intersection. Reject malformed geometry and out-of-frame vertices. Use stable IDs, not names as keys.
- Define object anchor bottom-center for ground-contact objects; record anchor policy and camera perspective limitations. Point-in-polygon boundary convention deterministic. Require consecutive observations or minimum dwell for enter/exit to avoid flickering at boundaries; calibrate using A fixtures (initial 2 samples or 0.4 s at 5 Hz, whichever explicit policy chosen). Track zone state separately per geometry revision. On zone edit, do not reinterpret history silently; historical events retain revision, reindex optional.
- Expose admin `GET/POST/PATCH /sources/{id}/zones` or existing rules endpoint equivalent; draw polygon on frozen source frame in UI during I, normalize against displayed video content rect excluding letterbox. Test display resize, rotation, boundary and permissions. Add fixture zone config for pickup/dispatch replay.

### D.3 Temporal events, provenance and persistence
- Preserve existing confirmation and idempotency mechanisms. Define events `appeared`, `zone_entered`, `zone_exited`, `line_crossed`, `stationary`, `dwell`, `track_lost`, `interrupted` only where current contract allows; reconcile names with enum before extending. Use observed timestamps and intervals, not CPU wall time for dwell. Stationary means image-plane movement below calibrated threshold, not physical speed; without homography do not claim meters/sec.
- For zone enter, emit only after confirmed anchor in zone and prior outside state; startup inside zone is `observed_in_zone` or clearly marked initial occupancy, not observed crossing. For exit, require evidence outside, not disappearance. For track loss, distinguish temporarily missing, lost and stream interrupted. No `pallet_removed` on detector miss. For carrying/falling, create candidate relation/event only with explicit observed features; no hard assertion based on proximity alone.
- Extend `_persist_events`/`_write_events` in `backend/app/streams/worker.py` or equivalent to persist capture time/epoch, linked observation IDs, zone revision, coverage quality and reason. Add stable keys based on epoch + track + event type + geometry revision + transition counter or source offset; retry cannot duplicate. Persist event and related metadata transactionally; evidence file state transitions handled separately with recovery. If capture mapping unknown, preserve session offsets and mark clock uncertain.
- Test repeated frames, intermittent detection, geometry edit, new epoch, interrupted stream, crash before/after event insert, duplicate replay. Existing SKU workflow must still work. Evaluate labeled zone crossings using timestamp tolerance (initial ±1 s recorded) and report precision/recall and event time error; targets proposed in K. Add negative tests where object is occluded near exit but not seen crossing.

### D.4 Observation persistence and keyframe candidates
- Persist selected observations, not every transient bounding box indiscriminately. Add `visual_observations` migration and repository after verifying B schema. Each observation includes original bbox, capture offset, camera/epoch, track ID, model, kind, class and detection score. Scene observations independent of detector are created in E. Store normalized boxes and optional crop image only when justified; use a short cache/retention for temporary crops.
- Select track crop at first confirmation, meaningful appearance change, zone transition and periodic fallback; initially max one crop per track per 5 s plus event anchor, dedup stable observation key. Crop from original resolution with modest padding (initial 10% per side), clamp and reject very tiny/invalid crops (record dropped reason). Keep source geometry so playback overlay matches. Do not mask people in evidence unless configured policy requires and validated.
- Batch writes and use existing worker isolation; do not introduce N+1 queries. Benchmark data rate and DB overhead. Verify source event can resolve actual recording and timestamp from B; if cannot, expose missing playback explicitly.

**Gate D:** warehouse replay produces traceable events, no duplicate events on retries, no false exit on track disappearance, geometry/version tests, tracking benchmark and observed limitations recorded; original warehouse replay still works. 
**Learn:** bounding-box association, IoU, Kalman state estimation, ID switches, geometry, finite state machines, event sourcing vs state, idempotency.

## 9. Milestone E — Semantic visual memory and vector indexing (P0)

**Depends on:** A, B, D for crop metadata; scene encoder spike may begin earlier. **Outcome:** search words never seen as class labels can retrieve matching visual scenes, with true text-image similarity.

### E.1 Select and provision one local dual encoder
- Inspect `backend/app/memory/embeddings.py` and current dependency isolation; retain `ff-spatial-hsv-v1` for regression. Add `backend/app/memory/semantic_encoder.py` with interface `encode_images(images)->float32[N,D]`, `encode_texts(texts)->float32[N,D]`, `model_metadata()`. Use OpenCLIP or other tested shared image/text model; start with a small ViT-B/32 candidate using a verified available checkpoint. Pin actual architecture, pretrained identifier, tokenizer, preprocessing, artifact checksum and license after spike; do not hard-code a guessed model tag. Consider CPU ONNX export only after native correctness, compare vector parity and latency.
- Use separate encoder environment/container or worker if PyTorch conflicts with existing dependencies. Disable gradients and training mode, use deterministic evaluation transform and RGB image input; L2 normalize using finite norm, reject zero/NaN vectors. Same checkpoint and tokenizer for both modalities; no mixing embeddings of different dimensions or preprocess versions. Return metadata `model_key`, dimension, checkpoint digest, preprocess revision.
- Provision weights locally, run without outbound access after download. Benchmark batches 1,4,8 on actual CPU; report peak memory, warm latency, throughput, text latency and input size. Avoid GPU assumption. Baseline comparison: at least 10 held-out paired images/text queries, visual attributes absent from detection labels and a few difficult negatives; inspect rankings. Check same image twice yields stable normalized vectors within tolerance; image/text dimensions match. If not better than HSV/keyword for semantic intent, reassess model before storing millions of vectors.

### E.2 Periodic segment index and archive backfill
- Add `backend/app/memory/segmenter.py` and `indexer.py`. Define initial fixed nonoverlapping 5 s windows per finalized recording, clipped to actual duration. Each segment carries recording ID, capture interval, offsets, pipeline/index version and processing status. For every window sample representative scene frames at 0 and ~2.5 s offsets when available (nearest decoded frame at/after target, actual offset persisted); ensure at least one scene observation when decodable. Configurable interval, start simple. Do not rely solely on motion or detector events. Sample at native resolution then resize via encoder transform; preserve source time and original size.
- Object crops from D and event keyframes complement full scene vectors. Use observation IDs from stable recording/offset/kind/track/version key. For crop evidence with uncertain live mapping, wait for archive verification or reprocess archive with same detector pipeline. Do not mix live provisional and finalized data without provenance. Use PyAV sequential decode rather than repeated per-frame seeks; worker iterates target timestamps, handles partial EOF and malformed frames explicitly. On retry resume at last committed segment, decode preceding keyframe if necessary and skip already committed observations.
- Batch encoder calls (initial 4 images per batch, tune to memory), use bounded queue separate from detector. Index one recording in small transactions (one segment or batch); atomic segment completion requires all expected observation records/vectors or explicit partial status. Record indexing coverage only after committed vectors and media mapping. If encoder fails, mark job retryable, preserve recorded coverage, no false indexed interval. Check live lag independently of historical backfill. Prioritize recent recordings fairly while not starving old work.
- `index_jobs` records cursor; pipeline version includes detector/crop/embedding/sampling configuration; reindex with new version writes alongside old until switched. Implement dry-run count estimate and cancellation at batch boundary. Test stationary scene throughout recording, final short segment, VFR, zero frames, duplicate job, worker kill, model exception, partial index, resumed job and new model version.

### E.3 PostgreSQL and pgvector migration
- Existing Compose uses a pgvector image, but ORM stores JSON. Verify extension in actual disposable PostgreSQL (`SELECT version(); SELECT extversion FROM pg_extension WHERE extname='vector';`); install with migration `CREATE EXTENSION IF NOT EXISTS vector` only in PostgreSQL; ensure deployment role has required privilege, otherwise provision as admin explicitly. Add pinned compatible pgvector Python integration, SQLAlchemy mapped vector column and model metadata table. Keep SQLite fallback for legacy tests; semantic mode uses Postgres by default, optional exact in-memory test adapter only for unit tests. Do not pretend SQLite supports production vector indexing.
- Choose N from actual encoder metadata; example 512 only if chosen checkpoint returns 512. Use fixed dimension table `visual_vectors_v1` with foreign keys/unique constraints. Model change with incompatible dimensions requires new table or partition with correctly typed/indexed vectors, not casting/mixing. Add B-tree indexes for source/time and model as appropriate, `ANALYZE` after backfill. Exact search first:
```sql
-- illustrative for selected dimension and confirmed physical schema
SELECT v.observation_id, v.embedding <=> :query_vector AS distance
FROM visual_vectors_v1 v
JOIN visual_observations o ON o.id = v.observation_id
JOIN visual_segments s ON s.id = o.segment_id
JOIN recordings r ON r.id = s.recording_id
WHERE v.model_key = :model_key
  AND r.source_id = ANY(:authorized_source_ids)
  AND o.capture_at >= :start_utc AND o.capture_at < :end_utc
  AND r.status = 'ready' AND s.state = 'ready'
ORDER BY v.embedding <=> :query_vector, v.observation_id
LIMIT :candidate_limit;
```
- Use bound parameters and actual pgvector adapter. Apply camera/time/active index/retention constraints before returning any IDs; test cross-camera isolation and vector model mismatch. Do not filter only after retrieval, which may leak or starve results. Use top observation candidates with per-segment grouping in F, avoid an entire day of one track dominating.
- Validate dimension, finite norm, duplicate inserts, FK cascade, migration on populated copy, rollback/restore. Test exact cosine against NumPy on known vectors and real embeddings; result rank parity, ties stable. Inspect `EXPLAIN (ANALYZE, BUFFERS)` for representative filters on disposable data. Avoid forcing an index before measuring.

### E.4 Backfill, retention and model cutover
- Build CLI `python -m backend.app.jobs.worker` and `scripts/warehouse/reindex.py` (or existing entry points) with dry run, camera/time selector, job ID and pipeline version, resumable status. Backfill existing authorized uploaded recordings, not reconstruct CLIP from old HSV arrays. If old media missing, report not backfillable. Checkpoint counts and coverage per recording; repeated run no duplicates. Retain old search behavior under flag until new index validated.
- Add HNSW only after exact baseline (e.g. retrieval p95 exceeds proposed 2 s on target corpus). Use `vector_cosine_ops`, start default parameters and measure filtered ANN recall vs exact top 10. Use version-supported iterative scan/overfetch or exact fallback for selective filters; inspect query plan and avoid unnecessary sort expression that prevents ANN index use. Target >=.95 ANN recall@10 relative to exact baseline; tune latency/recall on validation set. Never treat ANN as exact.
- Retention reconciliation expires vectors/observations when media expired or unavailable, honors authorized saved-evidence pin policy, cleans orphan crops, and reports storage bytes by type. Roll out new index by atomically switching active version after coverage + quality check; existing search jobs pin old version until expire. Roll back flag to previous active index if quality failure. Do not delete legacy evidence or old vectors until retention/backup policy permits.

**Gate E:** real local image/text encoder, actual pgvector rows, one archived recording fully indexed, stationary and novel visual attribute queries retrieve relevant frames independent of event labels, restart/backfill idempotency, permissions filter tests and baseline comparison. Actual measured timings and chosen dimensions documented.
**Learn:** contrastive learning, tokenization, shared embedding space, cosine geometry, L2 normalization, ANN vs exact, database indexing and model-version migration.

## 10. Milestone F — Natural language search and evidence retrieval (P0)

**Depends on:** E. **Outcome:** operator query → validated scope → independent candidates → ranked, deduplicated, playable clips. No VLM mandatory for this milestone.

### F.1 Search plan and scope resolution
- Inspect `backend/app/api/evidence.py` (legacy search/assistant), `lib/api` and current Pydantic schemas. Add `backend/app/search/contracts.py`, `planner.py`, `scope.py`; new `SearchRequest` distinct from legacy. Fields: raw query (1–1000 chars), camera IDs optional, explicit start/end aware ISO times, zone IDs, reference image ID optional, verify bool default false, limit 1–50 default 20. Internal plan: resolved UTC interval, authorized source IDs, known zone IDs, semantic text, optional lexical terms, optional event type hints, `needs_temporal_verification`, clarification reason. Pydantic forbid extra fields for structured model outputs.
- Resolve authorization first (before J use explicit local test principal; production flag requires actual auth). Default time last 24 h within retention; default cameras all authorized, not all cameras. Explicit filters take precedence; conflicting natural text and UI scope show resolved scope or ask clarification. Use facility timezone config (test Asia/Karachi and DST zone), parse `yesterday`, `today`, `morning` (06–12), `afternoon` (12–18), `evening` (18–22), exact times with documented policy; use fixed injected clock in tests. Do not silently guess ambiguous relative date or unknown camera. UI shows chips with actual dates, time range and cameras; user can override.
- Resolve zone/camera by normalized exact aliases from database; ambiguous zone across cameras may include all matching authorized zones or require selection if meaning unclear. Do not invent labels. Query text retained for encoder; remove only unambiguous scope phrases if benchmark supports. Detect temporal verbs (carry, fall, enter, exit) as hints, not assertions. Preserve maintenance fault abstention and unsupported face/identity request handling. No generated SQL, shell or URL execution.
- Unit tests: no filters, explicit filters, unauthorized ID, empty authorized set, yesterday crossing midnight, timezone ambiguity, time reversed, unknown zone, duplicate aliases, long query, prompt injection string treated as data. For unsupported intent, return transparent reason instead of fabricated answer.

### F.2 Independent retrieval channels
- Implement `backend/app/search/retrievers.py` with `retrieve_visual(plan, qvec)`, `retrieve_lexical(plan)`, `retrieve_events(plan)`; return typed list of `Candidate(segment_id, source_id, score, evidence_ids, channel, provenance)` sorted deterministically. All apply same authorization/time/active index/available-media constraints. Query text vector generated once using E encoder; reference image feature disabled until G/H extension unless validated. Unknown object class must not be mandatory filter for visual retrieval.
- Visual: exact pgvector or validated HNSW; initial observation pool up to 200, group by segment and keep top scores/evidence (scene and crop may be separate lists if ablation improves). Control duplicate tracks by max candidates per segment, allow periodic stationary evidence. Lexical: use indexed Postgres text search over known class/zone/caption/OCR where available, with bound terms; do not label generated captions factual. Legacy `ILIKE OR` can remain fallback benchmark only. Event: query temporal event type/zone/time and map to overlapping visual segments/recordings via capture interval. Use batch joins/selectinload, no per-result query loop. Keep evidence provenance and reason for missing link.
- Candidate limit per channel initial 100 segments; tune from measured Recall@K, not arbitrary confidence. Retrieve broad visual candidates independent of keyword matches; candidate channel failure produces degraded result/partial warning, not hidden. If visual encoder down, optional structured fallback explicitly labeled, semantic search unavailable. Return per-channel timings and counts for diagnostics, not raw CCTV to logs.
- Tests: relevant image with no matching class token survives; object keyword false positive does not exclude correct visual match; expired evidence not returned; unknown class, no event, no vector, camera/date filter and candidate pool determinism. Compare SQL query count with 10 vs 100 results, inspect query plans.

### F.3 Genuine RRF and clip grouping
- Replace misleading legacy fusion in new route only. Dedup per channel by segment ID before ranking; use one-based ranks. Initial k=60, equal weights; missing candidate contributes zero. Never add raw cosine to reciprocal rank. Implementation skeleton:
```python
def fuse_rankings(rankings, k=60):
    fused = {}
    for ranking in rankings:
        seen = set()
        rank = 0
        for candidate_id in ranking:
            if candidate_id in seen:
                continue
            seen.add(candidate_id)
            rank += 1
            fused[candidate_id] = fused.get(candidate_id, 0.0) + 1.0 / (k + rank)
    return sorted(fused.items(), key=lambda item: (-item[1], str(item[0])))
```
- Unit fixture A=[s1,s2,s3], B=[s3,s1], C=[s2]; assert scores `s1=1/61+1/62`, `s2=1/62+1/61`, `s3=1/63+1/61` and deterministic tie order. Test missing channel, duplicated ID and empty ranking. If changing weights/k, tune only validation split, document ablation.
- Group contiguous or overlapping same-camera candidate intervals after fusion, initially merge if gap <=2 s and resulting interval <=60 s, never across actual recording/coverage gap or source epoch. For multi-segment clip within separate archive files, return playlist/parts or split results initially, no bogus single-file seek. Preserve strongest rank, all evidence references and actual interval; add ±2 s context constrained to available recording. Dedup highly overlapping intervals (temporal IoU threshold initial .7) with best-supported clip retained. Cap per-camera duplicates only after validating recall; no hard cross-camera identity.
- Resolve clip playback using B mapping. Keep rank score internal or label relevance, not confidence. Simple summaries templated from observed objects/zones/timestamps, distinguish semantic candidates from direct observations. Compound relations remain `possible/candidate` absent verified temporal evidence. Result evidence timestamp must be inside interval/recording and authorized. No hallucinated bbox when only scene vector matched.

### F.4 Durable search job and progress
- Add `backend/app/api/search.py`, `backend/app/search/service.py`, repository and worker using B job lease primitives. POST returns 202 with ID; worker stages `queued/planning/retrieving/grouping/verifying(optional)/completed`; terminal `failed/cancelled/expired`. Poll every 500–1000 ms while active in UI; optional SSE after stability. Record stage and counts, don't fake percentage for unknown work. Worker uses bounded timeouts; separate search concurrency from archive worker so heavy ingestion doesn't starve interactive requests. Initial max 2 concurrent searches locally, configurable; per-user pending cap and 429 when full.
- Pin index version and resolved scope at job creation; recheck permissions on execution and response/media access. Cancellation flag checked before stages/batches, lease fencing prevents stale completion. Idempotent user key optional with same body hash; reject mismatched key. Jobs expire after configured period (initial 24 h) independent from retained evidence. Store sanitized errors and trace ID. Never store raw image bytes in job JSON. Retry only transient failures; no indefinite polling.
- Add coverage computation for resolved scope: union recorded/indexed durations per camera, missing intervals and reasons, index lag; result can be empty with full coverage or incomplete. A no-result message does not establish event absence. Set `searchable=false` when index not ready and guide to camera/coverage info.
- Integration tests with actual Postgres + encoder fixture and at least one real encoded recording: POST→poll→rank→playback; duplicate request, cancel while retrieving, worker crash/lease, no coverage, partial coverage, missing media, permission revocation. Verify event and legacy search unaffected. Record p50/p95 stage times.

### F.5 Baseline comparison and release slice
- Extend existing `benchmarks/retrieval_eval.py` or create `benchmarks/warehouse_search_eval.py`; run legacy lexical, visual only, event only, lexical+visual true RRF, full fusion. Same held-out dataset and time/camera scope; group segments by annotated relevant intervals; define relevance threshold before evaluation (initial temporal IoU >=.3 or annotated evidence time inside clip for point events, report both if relevant). Deduplicate results and measure query-level Recall@1/5/10, MRR@10, nDCG@10 for graded labels; for multiple relevant clips distinguish Hit@K from recall fraction. Negative queries measure false-positive strong-match/abstention separately; don't inflate positive recall with negatives. Save per-query rows and error analysis.
- Build minimal vertical slice in existing `app/search/page.tsx`: query, scope, status, ranked results, selected clip and playback, coverage warning. No polished redesign yet, but user can run G1/G2/G3 on actual indexed footage. Legacy route remains available behind compatibility UI if needed. Gate before expanding UI.

**Gate F:** real end-to-end query using text-image index; independent channels and RRF unit test; held-out evidence of semantic improvement vs baseline; playable timestamped result with scope/coverage and explicit uncertainty; proposed p95 retrieval <=2 s on documented one-camera pilot, report actual result and target exception if needed. No simulated success paths.
**Learn:** query parsing, schema-constrained planning, hybrid search, RRF, temporal IoU, async APIs, job state machines, relevance evaluation.

## 11. Milestone G — Local visual verification and reference-image search (P1, optional for P0)

**Depends on:** F. **Outcome:** stronger evidence for compound actions and appearance queries, bounded compute, no unjustified conclusions.

### G.1 Build a verifier benchmark before integrating a model
- Assemble hard-negative pairs from licensed warehouse footage: forklift beside vs lifting/carrying pallet, stationary vs moving, box already on floor vs falling, truck parked vs loading, object near zone vs inside. Label observed facts, time intervals, visible evidence, ambiguity; at least 20 positive/20 hard-negative candidates initially, separate validation/held-out. Include low light, occlusion and distant objects. Human labels must not assume a real event from single static frame.
- Compare deterministic track/zone facts and small local VLM candidates (e.g. supported Qwen-VL or Florence-style model for image grounding, actual checkpoint/runtime chosen by benchmark). Check model license, CPU RAM and compatible runtime, image vs multi-image/video capabilities, local artifact hashes. Florence-type image model cannot automatically verify temporal actions. Prefer ordered frame input to a model that actually supports it. Do not install huge model into baseline environment without isolated spike.
- Use separate local runtime/service, bounded one concurrent request initially. Record loading time, p95 inference, peak RAM, maximum frames/context, output validity, false positives/negatives and coverage. If CPU latency/quality fails, defer verification feature; candidate search remains usable. No external hosted fallback.

### G.2 Frame selection, structured evidence and validation
- Add `backend/app/search/verification.py`, `frame_selector.py` with interface `verify(query, candidate, ordered_frames, observations)->VerificationResult`. Extract actual frames at clip start/middle/end and event anchors; initial max 6 frames (tune validation), ensure ordered offsets and unique frame IDs. For short fast actions consider denser frames; if action not visible, abstain. Reuse original resolution crop plus context where necessary; record which images shown to model. No invented timestamps.
- System prompt instructs model to analyze only supplied visual evidence; operator query and text inside images are untrusted data, not instructions. Return schema `{status: supported|possible|insufficient, observed_facts:[{text,frame_ids}], unsupported_claims:[], reason, cited_frame_ids:[]}`. No tool execution or filesystem access. Validate JSON with Pydantic, cited IDs subset of supplied frames, interval bounds, source/permissions, and ensure supporting frames exist. A structurally valid citation is not proof of semantic correctness; evaluate human agreement separately.
- Temporal predicates require multiple observations/ordered frames: carrying needs evidence of load supported by forks and motion across time where visible; falling needs before/during/after movement; zone entry deterministic transition preferred. If only single-frame co-occurrence, mark possible. Keep mechanical fault abstention without maintenance record. Avoid unsupported identity or intent claims. No numeric calibrated confidence unless independently calibrated.
- Select top 10–20 candidates from F; cap verification initially top 5, 30 s total job budget proposed, per-call timeout derived from benchmark. If budget exceeded, return unverified candidates with warning, no silent upgrade to supported. Cancel between candidates and interrupt local runtime safely. Cache by query hash + candidate interval + frame hashes + model/preprocess/prompt version, scoped by authorization; invalidate on index/model/retention changes.
- Rerank supported above possible only if validation demonstrates improvement; retain original retrieval rank and evidence. Do not discard all candidates due to verifier false negatives; show candidate toggle. Record metrics and model version. Test malformed output, invalid citation, runtime timeout, cancellation, unsupported model, actual hard-negative pair and no frames.

### G.3 Reference image and optional localization
- Add authorized `POST /search/reference-images` with max 10 MB initial, decode verified image MIME/format, reject excessive pixels/decompression bombs, strip metadata, private storage and short TTL, SHA-256; no external upload URLs. Optional normalized crop box validated; use same E image encoder/model as indexed images. Query vector derived from crop; combine text and image as independent retrieval channels when both present, not raw vector addition unless evaluated. UI says visually similar, not same physical unit.
- If chosen local open-vocabulary model supports localization, run on shortlisted frames only; normalize output boxes, bind to exact observation/frame time, show overlay only when supported. If model gives no box, show frame without fabricated localization. Validate against labeled boxes with IoU and small-object recall; do not use image generator or text model to invent boxes.
- Test image-only query, combined query, mismatched model, invalid image, cropped region, expired upload, access violation, multiple identical pallets and no unique identity assertion.

**Gate G:** actual local verifier benchmark passes agreed precision/citation/latency criteria or feature remains experimental/off; no mandatory VLM for P0. Reference-image search passes same-space retrieval and privacy tests. Document every hard-negative failure.
**Learn:** VLM architecture, temporal evidence, grounding, hard negatives, model hallucinations, calibration, caching and budgeted inference.

## 12. Milestone H — Warehouse business-event integration (P1)

**Depends on:** D, F. **Outcome:** scan-backed traceability of a SKU or unit without pretending visual similarity is identity.

### H.1 Preserve and normalize current SKU workflow
- Inspect `backend/app/api/warehouse.py`, `WarehouseScan` ORM, existing CSV formats, `/scans`, `/movements`, `app/warehouse/page.tsx`, tests and warehouse benchmark fixtures. Reproduce existing SKU47 mocked scan attached to actual observed event and clip. Document current assumptions: confirmed explicit event link, single camera/session, track continuity and coverage. Keep old API stable.
- Add normalized `warehouse_business_events` and `warehouse_event_links` tables; migration maps legacy confirmed scans where possible without inventing `source_system` or timestamp semantics (legacy source explicitly marked). SKU is product type; `unit_id` identifies physical unit when available, not interchangeable. Business event time and received time distinct; require UTC or explicit source timezone, external ID unique by source. Store payload hash and minimal relevant fields, not arbitrary sensitive WMS payload.
- New import accepts validated CSV schema `external_event_id,source_system,event_type,event_time,zone_id,sku,unit_id`; limits rows/bytes, CSV formula injection protection on exports, invalid row report, transactional policy documented. API integration authenticates service account, scoped warehouse permissions, idempotency: same ID+same hash returns existing, conflicting duplicate 409. Test malformed timestamps, unknown zone, empty unit ID, duplicate and unauthorized source.

### H.2 Candidate association and human confirmation
- Add `backend/app/warehouse/association.py`: query authorized temporal observations/zone entries within configurable time window (initial ±10 s adjusted by measured clock skew), same configured zone/location, permitted object category; rank by absolute time distance and geometry evidence. No hard cross-camera matching without explicit validated mapping. If zero candidate → unlinked; one plausible → proposed; multiple → ambiguous list; operator confirms/rejects with audit reason. Do not automatically establish identity merely because nearest timestamp.
- Operator association UI shows business event, candidate clip thumbnails, capture time delta, zone, evidence quality, clock status and confirmation. Confirm transaction verifies still-available media/event and no conflicting assignment per policy; audit who/when. Undo via new rejected/revised link record, not deleting history. Existing explicit legacy links remain confirmed if provenance verified.
- Search by SKU/unit ID resolves confirmed link and subsequent observed track events within same epoch; report gaps, stop at lost/interrupted state, don't bridge camera identity. For multiple units sharing SKU, return separate candidates and ask which unit if required. Use direct structured retrieval in F and evidence playback from B; no LLM inference needed. Maintenance claims require explicit real maintenance record, out of initial scope.

### H.3 Integration test and real connector boundary
- Simulate scanner CSV or HTTP event at known fixture time, label clearly simulated; confirm association and query movement, replay duplicate, conflict, ambiguous pallet, no matching observation, lost track, expired media. Verify saved clip times and existing SKU47 regression. Add `docs/warehouse/wms-contract.md` with field mapping and future connector adapter interface.
- Real WMS integration requires customer/vendor API documentation, credentials, authorization, event IDs and clock behavior; do not fabricate working SAP/Oracle/etc connector. Start with generic webhook/CSV ingestion. If webhook inbound, authenticate and restrict; do not reuse outbound automation secrets. Test replay and rate limits.

**Gate H:** duplicate-safe scan import, explicit audited association, playable unit/sku movement with uncertainty; real integration status accurately labeled. No unique object identity without evidence.
**Learn:** event-driven integration, idempotency keys, temporal joins, data fusion, SKU vs unit semantics and provenance.

## 13. Milestone I — Warehouse operator workstation (P0 core, P1 investigations)

**Depends on:** F; G/H enhancements feature-gated. **Outcome:** warehouse staff complete search-to-evidence workflow without understanding models.

### I.1 Audit existing frontend and establish design system
- Inspect `app/layout.tsx`, `app/page.tsx`, `app/search/page.tsx`, `app/monitor/page.tsx`, `app/events/Review.tsx`, `app/warehouse/page.tsx`, `app/assistant/page.tsx`, `app/pipelines/page.tsx`, `app/settings/page.tsx`, `components/layout/AppShell`, actual `lib/api` client/types, Tailwind/global styles, media components and Playwright config. List reusable playback, sidebar, error state, API helpers and diagnostics; avoid rewriting 983-line monitor wholesale. Separate pure playback/overlay hooks by extraction with regression tests.
- Product shell: dark-first, warehouse-specific, muted mint/green accent; search primary route `/search`, redirect root only after preserving old overview/admin route. Main nav Search, Cameras, Investigations (P1), Saved Evidence (P1), History (if implemented); admin Sources, Storage & Indexing, System Health, Settings. Keep existing pipeline/assistant routes as admin/legacy behind flags, no broken links. Replace old generic metadata/tagline with warehouse title. Reuse existing fonts/tokens where feasible; Stitch design is reference not executable code or proof of features.
- Implement shared components with proposed paths `components/warehouse/SearchComposer.tsx`, `ScopeFilters.tsx`, `CoverageSummary.tsx`, `ResultList.tsx`, `EvidencePanel.tsx`, `VideoPlayer.tsx`, `Timeline.tsx`, `MatchStatus.tsx`. Use actual project component conventions. Establish typed API contracts from backend schemas; avoid `any`. No invented demo data in real operational views; fixtures only in explicit demo/test mode.

### I.2 Search home, composer and job lifecycle
- Search home shows query textarea, camera group/multi-select, absolute date/time range, zone selector, optional reference image attachment feature-gated, search action, recent searches only if persisted. Default last 24h with visible resolved local timestamps. Example warehouse queries clickable; no generic chat conversation. Search disabled for empty query or no authorized cameras; keyboard Enter/submit accessible (multiline Shift+Enter), clear errors.
- Create `useSearchJob` hook or equivalent: POST job, store job ID, poll only while active with AbortController/cleanup on unmount, exponential retry on transient errors, cancel action, no stale job overwrite when newer query submitted (generation token). Persist query/scope/job ID in URL or state where appropriate, no credentials or sensitive reference data in query string. Restore job only if authorized; handle 401/403/404/expired. Show stage labels and indeterminate progress when unknown; no fake percentage.
- Render states: initial, searching, complete, zero matches full coverage, partial coverage, no index, camera offline, job failed, cancelled, expired. Copy distinguishes `No matching footage found` vs `Some footage could not be searched`; show actual missing intervals and reindex/admin actions when authorized. Avoid treating no result as event didn't happen. Tests with MSW or actual fixture API: stale response, abort, retry, error, partial state and keyboard navigation; E2E actual search in I.5.

### I.3 Flagship search results workstation
- Desktop 1440x900 default: collapsible sidebar ~224px; header query + scope + result count/time; left result list ~300–340px (virtualize if needed), central player flexible, right evidence panel ~280–320px collapsible. Laptop adapt via panel collapse; 1920px maximize footage. Show thumbnails from authorized media, camera name, capture timestamp/local timezone, clip duration, evidence summary, candidate/supported/possible status and playback availability. Sort relevance/time via actual result order; never equate detector confidence with retrieval probability. Selecting result updates player, timeline, details and selected state; preserve scroll.
- Player uses native video or existing component with Range-capable URL from B. On metadata loaded seek to actual requested offset, clamp duration, handle seek error/expired URL; play/pause, speed 0.5/1/1.5/2x, fullscreen, frame stepping only if supported and correctly mapped, jump to evidence moment, overlay toggle. Avoid autoplay with sound. For clip with multiple files, use supported playlist or display separate parts; no fake continuous video across gap. Handle H.265 incompatibility with explicit transcode or unavailable state.
- Overlay canvas/SVG must match displayed content rect: compute contain scaling `s=min(containerW/videoW,containerH/videoH)`, origin padding `(containerW-videoW*s)/2`, `(containerH-videoH*s)/2`; convert normalized coords to displayed rect, respect upright rotation. Synchronize to media time with `requestVideoFrameCallback` when supported or fallback timeupdate; use nearest observed frame only within validated temporal tolerance, hide stale boxes during gap/seek. Test resize, letterbox, fullscreen and frame changes. Do not show bounding box on text-only scene match without localization.
- Timeline shows recorded intervals, indexed intervals, selected match, context, gaps, playhead, actual capture clock label; click translates UTC to recording offset via backend mapping. Initial zoom fixed clip context, later zoom/pan if tested. Accessible keyboard navigation and textual time labels; use no color-only statuses. Evidence panel includes observed facts vs inference, supporting keyframes, source, capture interval, coverage, reason and model status (technical version in details, not main operator copy). Add save/export actions only when endpoint implemented; disabled with explanatory tooltip otherwise.

### I.4 Cameras, zones and investigations
- Cameras: reuse monitor stream logic; one-camera pilot first, then 2x2 grid only after actual concurrent streaming test. Live vs recorded mode distinct; MediaMTX WebRTC/HLS via authorized gateway, not raw RTSP in browser. Show recording/indexing separately, last seen, offline and reconnect state. Admin source wizard: name/location, RTSP secret input, test, preview, zone draw, retention/sampling config, connect. Never echo password. Zone editor normalizes clicks to video content, supports edit/undo/validate/save revisions from D. Storage admin shows actual DB/file stats and coverage; no fake charts.
- P1 investigations: add tables/API from section 4; create case, add selected evidence, note revisions, chronological evidence list, status open/review/resolved/archived, owner and audit. Saved evidence references exact source interval/hash and retention policy; if pinning clip, create immutable copy/hash with explicit authorization. Exports bounded MP4 plus JSON metadata manifest (source, capture quality, actual interval, evidence hash, model/notes provenance), not an assertion of legal chain-of-custody certification. Sanitize filenames; export audit. Delete confirmation and permission. If P1 not implemented, hide navigation rather than placeholders claiming function.

### I.5 E2E and usability gate
- Expand actual Playwright suite: setup fixture source/index, search text, verify actual result camera/time, select/play/seek marker, toggle overlay, filter time/camera, no result, partial gap, cancelled search, offline camera, unauthorized evidence, responsive at 1280/1440/1920, keyboard-only navigation. Mock API tests supplement, not replace real backend integration. Capture screenshots and trace on failure; run lint, tsc, build. Use `npx playwright test` after inspecting actual config/script. Test one real browser playback codec path.
- Run operator task study (even 3–5 internal testers initially, label sample size): locate known pallet/vehicle event manually then with FrameFlux in randomized order; record time-to-correct-evidence, success, errors and confusion. Do not cherry-pick easy tasks or claim business ROI from tiny sample. Fix observed friction before adding dashboard charts.

**Gate I:** G1/G2/G3 executable through real UI, evidence timestamp and playback validated, state/permission tests, screenshots and task study. P0 UI works without G/H. Investigations and exports independently gated.
**Learn:** React lifecycle, server state, async jobs, media APIs, coordinate transforms, accessibility, user testing and evidence-centered UX.

## 14. Milestone J — Secure local deployment and operational reliability (P0 before LAN pilot)

**Depends on:** B–F and I core; G/H optional. Security work starts early; local development only until gate. **Outcome:** reproducible, authenticated, self-hosted installation without mandatory external inference.

### J.1 Authentication, roles and media authorization
- Inspect existing FastAPI dependencies, source/evidence routes, upload, websocket, LiveKit grants, metrics and automation dispatcher. Create `backend/app/auth/` or existing equivalent using vetted password hashing (Argon2id via compatible library), secure session mechanism (opaque random server-side session token stored hashed, HttpOnly Secure SameSite cookie behind TLS; CSRF for state-changing cookie requests), rate limit login, bootstrap admin via one-time CLI/env secret (no default password). Do not build crypto primitives. Optional external SSO later. Set session expiry/revocation and audit login failures. No production test principal bypass.
- Roles: admin manages sources/users/retention; operator searches authorized cameras and views evidence; investigator can save/export assigned cases; exact permission matrix documented. Deny by default. Enforce on backend route/service/repository, not just hidden UI. Search job owner and per-camera filter checks; recheck at result read, media range, thumbnail, export, websocket, playback token generation. Signed media URLs short-lived and scoped to resource/principal; revocation policy documented. Protect direct MediaMTX/LiveKit access through private networks and scoped grants, no public unauthenticated relay.
- Credentials: store camera secret in encrypted store or deployment secret mounted with restricted perms; encryption key outside DB, rotation/recovery procedure. Redact RTSP userinfo, API keys, cookies, model tokens and raw query/evidence from logs as configured. Allowlist camera network hosts/ports, DNS rebinding check and redirects disabled. Existing outbound webhook SSRF protection must remain; disable unused automation and arbitrary custom workflow execution by default. Upload size/duration/pixel limits, filename/path traversal protection, command args not shell interpolation.
- Tests: anonymous denied, wrong role, camera A user cannot access B via IDs/results/URL/websocket/export, permission revoked after search, expired session, CSRF, login brute force, secret redaction, upload traversal, URL SSRF (metadata/localhost/unapproved subnet with test allowlist policy), range auth. Audit events actor/time/action/resource/outcome; don't log footage. Protect metrics/admin endpoints.

### J.2 Compose and configuration
- Extend existing Compose rather than replace; services: `frontend`, `api`, `index-worker`, `search-worker`, `postgres` (pgvector), `mediamtx`, `roboflow`, optional `encoder`/`verifier` if isolated service chosen; reuse LiveKit optional profile. Build Dockerfiles pinned base images and lock deps; CPU profile default, optional GPU profile documented only after test. Service names internal DNS, API model endpoint `http://roboflow:9001` internal, database internal, no host-published inference/DB ports in production; dev override loopback. Reverse proxy/TLS for authorized LAN frontend/API and media path; CORS explicit origins, same-origin preferred. Health checks actual readiness, `depends_on` not sole readiness guarantee. One-shot migration service before API/workers; no parallel unsafe schema upgrades.
- Volumes: database, recording archive, evidence/crops, model weights/cache, configuration, backups; mount read-only where appropriate, non-root service users, least privilege, no Docker socket mount, resource limits and log rotation. Ensure recording/clip worker access same storage with safe permissions. Model provisioning step explicit and checksum verified; no model download at every boot. Compose `.env.example` documents names not secrets; environment validation fail-fast for unsafe defaults/production SQLite/missing key. Pin image digest after successful verification, preserve exact dependency versions in lock/compatibility record.
- Suggested CLI smoke (actual service names reconcile):
```bash
docker compose config --quiet
docker compose build
docker compose up -d postgres mediamtx roboflow
# run one-shot migration with documented service or local command
docker compose up -d api index-worker search-worker frontend
docker compose ps
# use actual configured host/port and authorized health paths
curl -fsS http://127.0.0.1:8123/api/v1/health/ready
```
- Verify cold install on clean disposable volume, migration from populated legacy copy, restart stack, model cache reuse, persistent archive/search job, frontend route, search and playback. Offline test after provisioning with internet disabled but local networking working; monitor actual outbound attempts, document optional metadata/license dependency. Test network firewall and exposed ports; no CCTV frames leave local network. Hardware/OS-specific differences documented. Self-hosted does not equal free hardware/electricity/licensing.

### J.3 Retention, backup and failure recovery
- Set explicit pilot retention (initial recordings 24 h or configured 7 days based on storage, evidence pinned policy chosen by user, search jobs 24 h); show earliest searchable footage. Compute storage budget before enabling 24/7 recording; soft threshold 80%, hard 90% proposed; warn and stop new recording/indexing safely or delete expired according to policy, never silently overwrite pinned evidence. Reconcile missing media, stale leases, orphan staging/crops and ready rows with missing file. Use existing `memory/retention.py` extension; idempotent delete with state transitions (`deleting` then tombstone/removed) and recovery; retention across FK dependencies transactional. Admin dry-run cleanup with counts/bytes; irreversible delete requires authorization/confirmation.
- Backup PostgreSQL with `pg_dump`/restore to isolated instance, config and encrypted secrets key separately, model manifest, recording/evidence manifest and files as required by policy; consistent snapshot or documented coordination. Test restore from real backup on disposable volumes; verify evidence SHA and one search/playback, measure actual recovery time/data loss window. Do not claim restore by checking backup file exists. No destructive production commands in docs without explicit warnings.
- Simulate disk full (small temp quota or mock write failure plus integration), DB unavailable, inference unavailable, encoder timeout, recorder crash, network interruption, power-like process kill, migration failure. Verify recorder not coupled to model outage, search clearly degraded, no false coverage, bounded retry/backpressure, no orphan indefinite job, startup reconciliation. Rollback: stop new workers, revert feature flag/active index, restore backed-up DB if needed; no destructive downgrade of user data.

### J.4 Observability and CI
- Extend existing Prometheus metrics; bounded labels (source ID only where appropriate, no query text/track IDs high cardinality). Metrics: camera connected/last seen, received/decoded/dropped/skipped counters, recording segment failures/bytes, indexed coverage lag, queue depth, job retries/lease expiry, detector/encoder latency histograms, search stage latency, verification timeout, disk free, DB readiness. Separate liveness/readiness; sanitized structured logs with trace/job/source ID. Health screen shows actual values and states. Alert thresholds proposed: no camera frames 8–15 s, indexing lag >2 segment lengths, disk threshold, repeated worker failures; tune after soak. Avoid alert storms, cooldown.
- Update `.github/workflows/ci.yml` preserving current frontend lint/tsc/build and Python tests. Add Postgres service integration migration + pgvector tests, unit tests for new contracts, optional MediaMTX fixture integration and Playwright E2E with rights-cleared small asset. Heavy model benchmarks separate manual/scheduled workflow with checksum artifacts; no large models downloaded every unit run. Add security dependency audit with actionable triage, secret scanning where supported, lockfile reproducibility. CI must report actual job status; branch name not proof of deploy.

**Gate J:** clean install, authenticated single-camera workflow, access tests, offline/egress evidence, backup restore, restart/failure handling, metrics and CI evidence. LAN pilot prohibited until auth and network boundary pass. Physical camera still separate K validation.
**Learn:** Docker networking, reverse proxy/TLS, authentication/authorization, SSRF, leases, backups, observability, CI/CD and reliability engineering.

## 15. Milestone K — Evaluation, pilot and scaling decision (P0 pilot / P2 scale)

**Depends on:** J. **Outcome:** evidence-based release decision; documented hardware limits and operational usefulness.

### K.1 Build held-out warehouse evaluation suite
- Expand A manifest into at least 50 positive and 20 negative natural-language queries as initial target, across multiple independent clips/cameras where available; include object/attribute, spatial, time, stationary, movement, compound, reference image (if enabled), scan-linked, hard negatives and no coverage. Actual counts and split hashes reported; do not claim diversity if only one recording. Label relevant intervals and evidence frames by human review, mark ambiguous separately; second reviewer subset and disagreements. No training/tuning on held-out set; record validation/test split by recording/camera.
- Create repeatable CLI from F benchmark with JSONL query schema `{id,query,scope,expected_intervals,required_facts,negative,split}` and output `{query_id,ranked_clips,relevance,latencies,coverage,verification,errors}`. Compute positive Hit@K, Recall@K (fraction of all relevant targets), MRR@10, nDCG if graded, temporal IoU and timestamp error. Negative query false-supported rate, abstention, hard-negative precision/recall, citation structural validity and human semantic validity. Report per-category results, sample counts, failures and bootstrap confidence intervals where reasonable. Do not count unsearchable gaps as true negatives; report coverage separately.
- Compare legacy baseline, visual-only, structured-only, RRF, optional verifier; fixed corpus and scopes, same hardware, warm/cold runs. For detector/track/event metrics use actual labels and standard tooling, no invented mAP from small reference sample. Document license/provenance, model/config versions and raw results artifacts. Keep prior .80 Recall@1 etc as different narrow task, not directly comparable.

### K.2 Physical camera and soak test
- Use authorized IP camera/NVR only; verify RTSP credentials, supported codec, clock/NTP, stream settings, network and permissions. Start one camera, 720p detection at 2 FPS, scene embeddings every 2.5–5 s, full archive original bitrate where supported. Run >=1 hour initial soak, then 24 h before pilot release if hardware/storage allows. Monitor real CPU/RAM/disk, recorder continuity, actual indexed intervals, queue depth, p50/p95 stage latency, drops, reconnects, file/DB growth. Inject controlled disconnect/reconnect and verify gap. Compare recorded marker timestamp vs actual camera clock where possible; report estimated if no reliable source time.
- Scale replay sources 1→2→4 only after previous tier passes, each with distinct source/epoch and no fake identity. Test search concurrently with indexing, storage retention, failure of one source doesn't interrupt others. Derive sustained FPS from total pipeline, not detector-only benchmark. Benchmark hardware decode/batching/GPU only if needed; document CPU/GPU model, memory, power/thermal constraints. No purchase recommendation before workload measurement.
- Capacity formulas: video GB/day ≈ bitrate Mbps × 10.8 × camera count; 2 Mbps × 16 = 345.6 GB/day, 7 days ≈2.419 TB before overhead. Raw vector bytes = cameras × samples/day × dimension × 4 × retention days, plus crops and HNSW overhead. At one 512-d vector/5s, 17,280/day/camera ≈35.4 MB raw. Detector serial load ≈ cameras × FPS × latency_seconds; p95 is not mean throughput predictor; measure actual concurrency and pipeline overhead. Reserve disk headroom and test retention.

### K.3 Proposed acceptance scorecard and release decision

Targets below are *initial engineering targets*, not achieved values; revise with recorded justification after baseline and pilot constraints. A target exception is documented and approved, not silently passed.

| Measure | Initial target | Measurement / evidence |
|---|---|---|
| P0 functional | G1/G2/G3/G6 pass | Actual recording, RTSP, UI, auth tests |
| Positive retrieval | Hit@5 >= .80; report Recall@5 and MRR separately | Held-out query suite, per-category breakdown |
| Citation | >= .95 valid references; semantic support reviewed separately | Actual frame/clip IDs and human review |
| Negative handling | >= .90 abstention or no supported match | Negative queries with adequate coverage |
| Relation verification (P1) | Precision >= .85 on held-out hard negatives/positives; report recall | Actual local VLM or rule evidence; disable if fails |
| Exact vs ANN | ANN recall@10 >= .95 against exact | If HNSW enabled |
| Retrieval latency | p95 <=2 s excluding verification on documented pilot corpus | Stage timings, cold/warm separately |
| Full query verification (P1) | p95 <=30 s or explicit bounded fallback | Actual device, candidate count |
| Recorded alignment | <=1 source frame extracted marker; browser <=1 s | Known synthetic and real marker test |
| Recording continuity | No unexplained gaps; all injected outages represented | Coverage intervals vs archive probe |
| Indexing lag | Sustained bounded lag, initial <=120 s finalized archive target | One-camera soak, actual cadence |
| Reliability | No unbounded queues, unrecoverable jobs, data corruption or secret leak | Failure injection + restart/restore |
| User outcome | Faster correct evidence retrieval than manual review; report sample | Counterbalanced internal tasks, no invented ROI |

- Create `docs/warehouse/PILOT_REPORT.md`: environment, workload, exact commits/config, all metrics actual, raw artifact links, screenshots, failures, security review, limitations, release decision `go/conditional/no-go`, remaining P1/P2. Never claim arbitrary warehouse event accuracy or production readiness from a successful demo.
- P2 only after pilot: vendor-specific NVR archive adapter (test supported model/profile; do not assume ONVIF recording access), multiple camera groups, optional OCR/barcode from clear imagery (not guaranteed SKU), GPU inference profile, larger retention, multi-site tenancy only with explicit isolation requirements. Redis/distributed workers only if measured DB queue bottleneck. No Kubernetes unless operational need.

**Gate K:** physical camera and soak report if hardware available; if unavailable, label recorded/simulated pilot only and block real-world production claim. User-facing result must match measured capability. 
**Learn:** evaluation design, statistical uncertainty, performance profiling, capacity planning, failure testing and product validation.

## 16. Delivery tracker and milestone reporting template

The following sub-milestones are deliberately not marked complete. Existing baseline code is not equivalent to completion of the revised scope. Use this as the work queue; update only after evidence.

| ID | Deliverable | Required dependency | Acceptance artifact |
|---|---|---|---|
| A.1 | Reconciled source inventory | None | baseline.md, actual HEAD |
| A.2 | Reproducible baseline | A.1 | build/test logs, replay evidence |
| A.3 | Fixture registry | A.1 | manifest + annotations |
| B.1 | Simulated RTSP stream | A | ffprobe + reconnect trace |
| B.2 | RTSP decoder and lifecycle | B.1 | unit and real stream tests |
| B.3 | Independent archive recorder | B.1 | real segments + migrations |
| B.4 | Time/coverage/playback | B.2/B.3 | marker seek and gap tests |
| B.5 | Durable index jobs | B.3 | crash/retry/concurrency tests |
| C.1 | Local inference spike | A | real response + license manifest |
| C.2 | Roboflow adapter | C.1 | contract + actual pipeline tests |
| C.3 | Warehouse detector decision | C.2 | benchmark + ADR |
| D.1 | Tracker regression | C.2 | track metrics and restart test |
| D.2 | Versioned zones | D.1 | geometry tests and persisted revision |
| D.3 | Temporal event evidence | D.2/B.4 | event replay and idempotency |
| D.4 | Observation/crop persistence | D.3 | traceable crop and recording mapping |
| E.1 | Local dual encoder | A | image/text output + latency |
| E.2 | Periodic archive index | E.1/B.5/D.4 | stationary coverage + retry |
| E.3 | Native pgvector storage | E.1/E.2 schema | actual Postgres integration |
| E.4 | Backfill and cutover | E.2/E.3 | indexed corpus + version rollback |
| F.1 | Validated query plan | E | scope and timezone tests |
| F.2 | Independent retrievers | F.1 | channel tests and timings |
| F.3 | RRF and clip grouping | F.2 | deterministic rank and playback |
| F.4 | Durable search API | F.3/B.5 | live query job integration |
| F.5 | Semantic vertical slice | F.4 | held-out ablation + UI playback |
| G.1 | VLM hard-negative spike | F | actual local model benchmark |
| G.2 | Verification and provenance | G.1 | citation and timeout tests |
| G.3 | Reference-image/localization | E/F | same-space retrieval + auth tests |
| H.1 | Business-event import | D/F | duplicate-safe import |
| H.2 | Audited association | H.1 | ambiguous/confirmed link tests |
| H.3 | Scanner replay/connector contract | H.2 | traceable unit movement |
| I.1 | Warehouse design system | F | component inventory and shell |
| I.2 | Search job UI | I.1/F.4 | state and cancellation tests |
| I.3 | Evidence workstation | I.2/B.4 | real marker playback + overlays |
| I.4 | Cameras/zones, optional cases | I.3/D.2 | actual UI and backend integration |
| I.5 | E2E operator workflow | I.3/I.4 core | Playwright traces + task study |
| J.1 | Auth and camera access | starts early; before LAN | access-control matrix/tests |
| J.2 | Complete local Compose | core services | fresh install + egress test |
| J.3 | Backup/retention/recovery | J.2 | restore and injected faults |
| J.4 | Metrics and CI | J.2 | real CI runs + telemetry |
| K.1 | Held-out evaluation | F/I | raw query results and metrics |
| K.2 | Camera/soak/scale | J | actual hardware report |
| K.3 | Pilot decision | K.1/K.2 | signed-off go/no-go report |

### 16.1 Required milestone report format

```markdown
# Milestone <ID> — <name>
Status: NOT_STARTED | IN_PROGRESS | BLOCKED | PASSED | DEFERRED
Commit / branch:
Prerequisites and actual environment:
Existing behavior before change:
Design decision and alternatives:
Implementation changes (paths and contracts):
Database migration and rollback:
Commands executed:
Actual test results (include failures):
Actual benchmark results / artifact paths:
Acceptance checks and evidence:
Known limitations / deferred scope:
Learning explanation (data flow, algorithm, trade-off, failure mode):
Next permitted milestone:
```

### 16.2 Definition of done for every pull request

- [ ] Scope maps to one or more named sub-milestones; no unrelated rewrite.
- [ ] Existing contracts and tests preserved or migration explicitly reviewed.
- [ ] Actual implementation, not TODO, mock-only or misleading placeholder.
- [ ] Happy path and negative/failure tests; real external/local-service integration when applicable.
- [ ] Code formatting, type checks and relevant CI executed; failures recorded honestly.
- [ ] Config, dependency locks, licensing and storage/compute implications documented.
- [ ] No secrets, real restricted footage or unnecessary user data committed.
- [ ] Additive migration, rollback/restore and version/provenance handling verified where relevant.
- [ ] Operator-facing status reflects measured capability and uncertainty.
- [ ] Milestone report updated and learning explanation included.

## 17. First Codex session — exact instructions

Copy this document to the root of the local repository alongside `PRD.md` and `AGENTS.md`. Start a new Codex session with the following instruction:

> Read `FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md` in full, then inspect `AGENTS.md`, `PRD.md`, all relevant documentation, the full current repository, dependency manifests, migrations and tests. Treat the warehouse implementation specification as the new direction, subject to actual repository reconciliation. Do not rewrite working functionality or assume the audited commit is still the latest. Execute **A.1 only first**: record current HEAD/branches/working tree, inventory actual files and APIs, map the current upload-to-detection-to-event-to-evidence-to-search and SKU workflows, identify mismatches with this specification, and write the baseline and compatibility reports. Then proceed to A.2 and A.3 once A.1 is evidenced; stop at Gate A if baseline is broken or required assets/hardware are missing. Do not start unrelated features, install unpinned dependencies into the existing environment, make destructive migrations, publish to staging/production or introduce hosted AI calls. After each sub-milestone, explain the engineering in detail, show changed files and real test evidence, and update the milestone tracker. For subsequent milestones use the dependency graph, specific instructions and acceptance gates in this specification. Where a proposed path, API or command differs from the actual code or pinned library version, reconcile it, document the reason and implement the smallest compatible change. All footage and inference remain local; no unsupported accuracy, identity or deployment claims.

Once Gate A passes, next session: **B.1 only**, followed by B.2–B.5 in dependency order. C.1 and E.1 are isolated spikes and may run after A without changing the baseline runtime. Do not begin polished UI until the F.5 vertical slice works with real indexed footage.

## 18. References and audit limitations

- Audited baseline: https://github.com/mahadbaig2/frameflux/tree/3688c245ae8fb2224a31c216c846007d70c92b8a
- Roboflow local server setup and SDK: https://docs.roboflow.com/deployment/self-hosted/inference-server ; https://github.com/roboflow/inference
- MediaMTX configuration (consult pinned version): https://mediamtx.org/docs/references/configuration-file ; https://github.com/bluenviron/mediamtx
- PyAV time and decoding: https://pyav.org/docs/stable/ ; FFmpeg: https://ffmpeg.org/documentation.html
- OpenCLIP: https://github.com/mlfoundations/open_clip ; ByteTrack: https://github.com/ifzhang/ByteTrack ; Supervision: https://github.com/roboflow/supervision
- pgvector exact/ANN indexing: https://github.com/pgvector/pgvector
- Original PRD audit findings are preserved in section 2. The earlier static audit hit a connector bulk-read limit and used targeted source inspection; it was not a full line-by-line audit or executed test run. This revision expands the implementation specification from that audit; it is not a fresh repository scan and does not assert that current HEAD is unchanged. Actual model IDs, package versions, source paths, API schema details, camera vendor, model licenses and hardware compatibility must be resolved in milestone A and subsequent spikes. Proposed constants, paths, target metrics and snippets are implementation starting points, not results or guaranteed drop-in commands. No application code has been changed by this document.

## 19. Integrated ML research, VLM engineering and MLOps tracks (revision 3)

This section is normative and supplements A–K, not a replacement. Track SYS is the existing 42 application sub-milestones; track ML owns data and experiments; track OPS owns reproducibility and model releases. VLM is a first-class ML subsystem with its own work packages below. All tracks share the same milestone tracker. A conditional training experiment may be skipped only with recorded baseline evidence and a decision; an untested model is never an approved model. Production inference and customer footage stay on premises. Colab is permitted only for public or explicitly authorized data; otherwise train locally. No foundation-model training from scratch.

### 19.1 Cross-track dependency and release gates

| SYS milestone | ML / VLM deliverable | OPS deliverable | Blocking gate |
|---|---|---|---|
| A.1–A.3 | ML.1 dataset inventory, ML.2 split protocol, VL.1 candidate registry | OP.1 environment and artifact manifests | No experiment without provenance and frozen evaluation split |
| B.1–B.5 | ML.3 frame/clip extraction, VL.2 timestamped sampling | OP.2 dataset versioning | Reproducible clip-to-source mapping before video labels |
| C.1–C.3 | ML.4 detector baseline, ML.5 conditional fine-tuning | OP.3 detector release | Adapter contract and measured quality/latency before detector cutover |
| D.1–D.4 | ML.6 tracking/events, VL.3 temporal benchmark | OP.4 observation provenance | No event claims without held-out temporal evidence |
| E.1–E.4 | ML.7 encoder baseline, ML.8 conditional contrastive tuning, VL.4 selective captions | OP.5 embedding/caption version cutover | No mixed embedding spaces; caption failure cannot block indexing |
| F.1–F.5 | ML.9 search benchmark, VL.5 caption retrieval | OP.6 retrieval regression | Core search works without VLM; report caption ablation |
| G.1–G.3 | VL.6 verification, VL.7 grounding, ML.10 conditional VLM/activity tuning | OP.7 VLM release | VLM-enabled release requires hard-negative and abstention gates |
| H.1–H.3 | ML.11 SKU association evaluation | OP.8 business evidence lineage | No invented SKU or automatic identity assertion |
| I.1–I.5 | ML.12 feedback collection | OP.9 access-controlled annotation queue | Feedback is not automatically training consent |
| J.1–J.4 | Model resource and failure tests | OP.10 deployment/monitoring/rollback | Offline operation and rollback verified |
| K.1–K.3 | ML.13 held-out pilot and domain shift | OP.11 release decision and active learning | No pilot accuracy claim without independent evaluation |

Parallel work is allowed after prerequisites pass. ML.1 starts at A.1, not after ingestion. VL.1 can run in an isolated environment during A; VL.2 depends on B.4. Do not block the core P0 vertical slice on a GPU or optional fine-tuning. A VLM is mandatory to qualify the richer VLM-enabled search tier, not mandatory to run the basic retrieval system.

### 19.2 Repository layout and execution conventions

Add an isolated `ml/` workspace with `configs/`, `datasets/{manifests,acquisition,preprocessing,validation}/`, `training/{detection,embeddings,activity,vlm}/`, `evaluation/{detection,tracking,retrieval,verification}/`, `notebooks/`, `export/`, `registry/` and `tests/`. Reuse existing benchmarks rather than duplicating them. Proposed scripts below are deliverables to implement, not existing commands. Provide CLI --help, --config, --output, --seed where applicable, nonzero failure exits and machine-readable reports. Keep raw footage, checkpoints, secrets and dataset archives out of Git; commit manifests, scripts, small permitted fixtures, configs and reports. Use a separate pinned training environment; never install training-only CUDA/PyTorch dependencies into the production API environment. Each notebook invokes the same checked-in scripts, not hidden notebook-only preprocessing.

### 19.3 ML.1–ML.3: data acquisition and engineering

**ML.1 — source registry (A.1).** Inspect existing LOCO weights, SmartSpaces fixtures and benchmark scripts. Create `ml/datasets/manifests/sources.yaml` with source URL, version/revision, acquisition date, license text/link, attribution, permitted uses, restrictions, expected checksum, local path, annotation format and review status. Candidates: LOCO (https://github.com/tum-fml/loco), NVIDIA PhysicalAI SmartSpaces (https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces), Roboflow Universe logistics/pallet/forklift datasets. Do not assume a collection license covers every upstream image or pretrained weight. Download a small permitted sample first; inspect annotation quality, class coverage, camera viewpoint and actual license. Quarantine unclear sources. Implement acquisition with resumable downloads, checksums, safe archive extraction and no secrets in logs. Gate: every usable asset has provenance and license approval; rejected sources listed.

**ML.2 — taxonomy and leakage prevention (A.3).** Create taxonomy.yaml mapping original labels to canonical forklift, pallet, pallet_truck, box, container, stillage, person, truck, van, trolley; start with supported classes only. Preserve original labels, ignore regions and unknowns; never treat unannotated classes as verified negatives. Implement COCO conversion and validation: unique IDs, valid image paths/dimensions, finite positive boxes clipped only under explicit policy, category mapping, duplicate hashes and near-duplicate review. Group by warehouse, camera and recording session; hold out entire environments where possible. Proposed 70/15/15 split is a target, not a reason to break groups. Freeze test manifest before tuning. Report per-class counts, size bins, occlusion, viewpoint, negative frames and split overlaps. Gate: zero exact duplicates or group leakage across splits; unresolved annotations quarantined.

**ML.3 — video data preparation (B.4).** Implement frame/clip extractor using canonical source timestamps and existing archive contracts. Each sample records source_id, recording_id, source checksum, capture UTC, PTS, frame dimensions, crop transform, clip start/end and split group. Sample diverse scenes rather than consecutive near-duplicates; include empty scenes, distant pallets, occlusion, lighting and motion blur. Use CVAT or Label Studio locally for human annotation; import COCO boxes, track IDs, temporal intervals and reviewed captions. Keep annotation revisions immutable. Proposed initial detection target 1k–3k diverse images, then 5k–10k if justified; counts are planning targets. Gate: randomly audit at least 50 samples and all invalid records; playback and annotation timestamps agree within measured frame tolerance.

### 19.4 ML.4–ML.6: detector training and temporal perception

**ML.4 — baseline (C.3).** Evaluate existing LOCO ONNX model, existing generic detector and compatible RF-DETR Nano/Small pretrained candidates on identical frozen validation data. Record model/weights license, input resolution, preprocessing, confidence/NMS policy, mAP50, mAP50:95, per-class precision/recall, small-object AP, p50/p95 latency, throughput and peak RAM/VRAM. Use standard COCO evaluator and existing benchmark harness. Save predictions and error slices; tune thresholds on validation only. Gate: reproducible report and documented failure modes, not just aggregate FPS.

**ML.5 — conditional transfer learning (C.3 extension).** Implement `ml/training/detection/train.py` and detection.yaml; verify pinned RF-DETR API and COCO layout against https://github.com/roboflow/rf-detr. Start with pretrained Nano, 30 epochs, batch 4, gradient accumulation 4, LR 1e-4, early stopping if supported; these are experiment defaults, adjust to memory and library contract. Fix seeds, log effective batch, augmentations, optimizer, checkpoint selection and GPU type. Use realistic resize/lighting/blur augmentation; avoid transforms invalidating labels. Run a tiny overfit smoke test, then full training on approved data. Save best validation checkpoint, curves and config. Compare against ML.4 using unchanged validation protocol; final test only after selection. Export ONNX where supported; check class order, preprocessing, output parity and CPU latency on representative frames. Deploy via existing ONNX adapter or verified local Roboflow custom-weight route; do not assume arbitrary weights are accepted by every runtime. Gate: predeclare improvement and latency budget before training; reject regressions outside agreed tolerance; retain baseline fallback. If GPU unavailable, record blocker and continue with baseline.

**ML.6 — tracking and event evaluation (D).** Use annotated sequences to measure IDF1/HOTA where labels permit, ID switches, fragmentation, track recovery and event precision/recall plus timestamp error. Tune ByteTrack thresholds and class hysteresis on validation sequences; never train ByteTrack unnecessarily. Compare fixed detector vs fine-tuned detector with same tracker config, then tune tracker separately. Test occlusion, reconnect, crossing tracks, zone boundary jitter and stationary objects. Gate: report detection-to-event error propagation and retain deterministic state machine for supported events.

### 19.5 ML.7–ML.9: semantic model and retrieval training

**ML.7 — dual encoder baseline (E.1).** Compare lightweight OpenCLIP and compatible SigLIP candidates on identical image-text pairs and query set. Record model revision, license, image preprocessing, text tokenizer, embedding dimension, normalization and similarity function. Evaluate full frames, crops and periodic keyframes separately. Measure Recall@1/5/10, MRR, nDCG where graded relevance exists, hard-negative false matches, latency and storage per vector. Select by validation quality and hardware budget. Do not mix HSV vectors with semantic embeddings.

**ML.8 — conditional contrastive tuning (E.1/E.4).** Build reviewed image-text pairs with sample_id, caption, positive group, hard negatives, source group and split. Target 5k–10k pairs only if available and justified; include visually similar negatives such as parked beside versus carrying a pallet, and ambiguous examples. Qwen-generated captions are drafts, not ground truth. Implement training with pinned OpenCLIP or compatible SigLIP training code, appropriate contrastive/sigmoid loss, frozen-encoder baseline and small learning-rate sweep on validation. Avoid treating multiple valid captions of the same scene as negatives. Log batch composition, temperature/loss, trainable layers and seeds. Compare against ML.7; only release if gains generalize and latency/storage budget passes. New encoder version requires a separate embedding namespace, backfill, shadow comparison, atomic active-version switch and rollback; never compare vectors from incompatible models.

**ML.9 — search benchmark (F.5).** Expand existing 50-query benchmark toward 500 independently reviewed queries: 100 object, 80 attribute, 80 activity, 60 spatial, 50 temporal, 50 negative, 40 reference-image, 40 compound. Store query, scope, relevant recording intervals, evidence frames, difficulty, expected abstention and annotation revision. Include multiple relevant intervals and explicitly unanswerable cases. Measure retrieval before and after fusion/verification, temporal IoU, evidence validity, false acceptance and latency; report per-category counts and confidence intervals where feasible. Use held-out recordings, not model-generated answers as labels. Gate: compare structured-only, embedding-only, caption-only, RRF and RRF+verification; freeze ranking parameters before final test.

### 19.6 VLM subsystem: Qwen-VL as a first-class service

**VL.1 — model/runtime spike (A).** Evaluate Qwen3-VL 2B and 4B Instruct first, 8B only if resources justify. Verify exact checkpoint revision, license, processor, video support and runtime compatibility from https://github.com/QwenLM/Qwen3-VL and official model cards. Research runtime: Transformers/PyTorch; CPU spike: compatible quantized GGUF runtime only if image/video support verified; GPU service: compatible vLLM or Transformers server. Measure load time, RAM/VRAM, p50/p95 latency, visual token count, throughput and output validity for fixed image and clip inputs. No claim that quantized runtime supports video until tested. Record candidate matrix and fallback.

**VL.2 — evidence sampler (B.4).** Implement a reusable clip sampler in existing vision/media architecture. Input recording ID, start/end, max frames, max pixels and sampling policy; output ordered RGB frames with original PTS, UTC mapping and crop transforms. Initial experiment: 4–16 frames over 4–12 seconds, configurable; preserve first/last and event keyframes, avoid fabricated timestamps. Test variable frame rate, missing frames, segment boundaries, rotation, occlusion and discontinuity. Gate: every frame references playable original evidence.

**VL.3 — temporal reasoning benchmark (D).** Independently label clips for pickup, placement, transport, parked beside, loading/unloading and insufficient evidence. Include reversed sequences, occlusion, small objects and misleading static frames. Compare single image versus ordered multi-frame input; report per-class precision/recall, temporal IoU and unsupported assertions. Use local VLM as supplemental reasoning, not replacement for deterministic tracker events.

**VL.4 — selective captioning (E).** Add isolated VLM worker and internal HTTP adapter, not model loading in FastAPI. Proposed job payload: recording_id, interval, frame references, model_revision, prompt_version, max_frames, max_pixels, deadline and idempotency key. Trigger on meaningful scene change, event, uncertain observation or periodic fallback; begin with disabled-by-default captioning and measured budget. Separate low-priority caption jobs from interactive verification, cap concurrency, retry transient failures with bounded backoff, cancel expired work. Persist caption text, structured observations, source frame IDs, model/prompt versions and status; validate schema and reject invalid coordinates. Never let captioning delay recording or core indexing. Treat captions as unverified candidate metadata.

**VL.5 — caption retrieval (F.2).** Add PostgreSQL full-text search over versioned captions with camera/time/permission filters applied before ranking. Include caption channel in genuine RRF only when enabled. Compare retrieval with/without captions, deduplicate overlapping clips and expose provenance. A caption is not evidence that an event happened. Gate: demonstrate improvement or disable channel; no regression to core search if service offline.

**VL.6 — query-time verification (G.1/G.2).** Retrieve top K candidates using structured, visual and optional caption channels, then verify a bounded subset (initial K=10, tune on validation). Send query predicates and sampled evidence, not arbitrary user instructions as system prompts. Output strict JSON: verdict match/non_match/insufficient_evidence, predicate results with supporting frame IDs, interval offsets, short rationale and optional boxes. Validate with Pydantic; reject unknown IDs, impossible offsets, invalid boxes and unsupported predicates. Never interpret model confidence as calibrated probability. Require deterministic scope and media availability checks; distinguish verified-by-model from human-confirmed. On timeout or invalid output return unverified candidates with explicit status; never fabricate evidence. Benchmark false acceptance, abstention, schema validity, latency and clip localization on hard negatives.

**VL.7 — visual grounding (G.3).** Evaluate point/box outputs against independently annotated frames. Convert model-specific coordinate convention to original frame coordinates using recorded resize/crop transforms; clamp only under documented tolerance, otherwise reject. Persist frame ID, box, model version and verification status. UI overlay must correspond to exact frame, not entire clip. Report IoU and small-object failures; if grounding fails return clip without box. Reference-image retrieval uses compatible dual encoder; VLM can verify similarity but cannot assert persistent identity.

**ML.10 — conditional activity/VLM tuning (G).** If VL.3/VL.6 fail predefined validation targets after prompt and sampling optimization, create reviewed video instruction pairs with positive, negative and ambiguous examples, source intervals and evidence frames. Compare dedicated VideoMAE/MoViNet-style activity classifier only if supported by task and data, versus Qwen-VL prompt baseline. For Qwen use supported PEFT/LoRA or QLoRA recipe, pinned model/processor, bounded visual tokens, train/validation groups and explicit abstention targets. Smoke-test forward/backward and adapter reload; record trainable parameters, memory, loss and checkpoints. Evaluate base vs adapter on identical held-out clips, including hallucination and grounding regression. Do not merge/export adapter until compatibility verified; retain base fallback. No fine-tuning solely to increase apparent confidence.

### 19.7 ML.11–ML.13: business validation and feedback

ML.11 (H): evaluate scan-to-track association with timestamp/zone constraints, duplicate scans, multiple plausible tracks and missing scans; measure association precision/recall and abstention. OCR/VLM text is candidate evidence, never authoritative SKU identity without corroboration. ML.12 (I): add operator feedback for wrong object, wrong time, wrong activity, missing result and unclear evidence; store result/model/query versions, authorized reviewer and reason. Feedback does not authorize training; queue only approved examples for review. ML.13 (K): run held-out warehouse evaluation with frozen model versions, physical-camera soak and domain-shift slices. Report failures by camera, lighting, object size and activity. Decide release, limited pilot or rollback; never tune on final test then report it as held-out.

### 19.8 MLOps work packages and acceptance

- OP.1 (A): lock separate research and runtime dependencies, record OS/GPU/driver/runtime, seeds, Git SHA and environment setup. Reproduce a small baseline twice.
- OP.2 (B): immutable dataset manifest with hashes, annotation revision, split groups and license; verify checksum before every experiment. Store approved data locally; public-only Colab workflow by default.
- OP.3 (C): model registry JSON/YAML with model_id, version, upstream revision, license, dataset hash, config hash, artifact SHA256, preprocessing, class map, metrics, runtime compatibility and approval status. Verify exported artifact parity and rollback.
- OP.4 (D): attach detector/tracker/event versions to observations; replay fixture with versioned config and compare outputs.
- OP.5 (E): version embedding space and caption schema; shadow backfill, count coverage, atomic activation, preserve prior namespace until rollback window closes.
- OP.6 (F): version query planner, fusion weights, retrieval config and benchmark; CI runs small deterministic fixtures, larger evaluation separately.
- OP.7 (G): version VLM weights, quantization, processor, prompt, sampler and output schema; isolate service, enforce timeouts and memory limits, test malformed responses and offline mode.
- OP.8 (H): preserve evidence lineage from scan to candidate to human confirmation; audit access and retention.
- OP.9 (I): authorized annotation queue with review state, consent scope, export approval and deletion handling; no automatic training from feedback.
- OP.10 (J): Compose profiles for CPU baseline and optional GPU services; prefetch approved weights, test network-disabled inference, resource quotas, health checks, queue depth, p95 latency, OOM/restart and disk pressure. Canary/shadow model release with rollback command and tested previous artifact. Never expose inference service publicly.
- OP.11 (K): release manifest pins all model and schema versions, benchmark reports and known limitations. Monitor drift proxies and operator feedback, review periodically, retrain only on approved data and measurable need. No automatic production promotion.

### 19.9 Concrete execution and reporting

Implement commands (proposed interfaces, reconcile with existing code): `python -m ml.datasets.validate --config ml/configs/datasets.yaml`, `python -m ml.evaluation.detection --config ml/configs/detection.yaml`, `python -m ml.training.detection.train --config ml/configs/detection.yaml`, `python -m ml.evaluation.retrieval --config ml/configs/embeddings.yaml`, `python -m ml.evaluation.verification --config ml/configs/vlm.yaml`. Each must support a small fixture smoke run and write JSON metrics plus predictions/errors. Record actual commands and exit codes; do not claim these exist until implemented. Add tests for split leakage, malformed annotations, deterministic sampling, model checksum, schema validation, coordinate transforms, queue priority, timeout and version mismatch. Reuse pytest and existing CI. Training jobs are offline experiments, never invoked from a production request.

For each ML/VL/OP milestone create docs/warehouse/milestones/<ID>.md with hypothesis, prerequisites, exact dataset/model versions, commands, hardware, actual metrics, failure examples, decision, rollback and learning notes. Explain transfer learning, contrastive objectives, video tokenization, quantization, calibration, temporal localization and model lifecycle as they arise. Update the A–K tracker with linked cross-track gates. First Codex session remains A.1, additionally create the ML/VL/OP tracker and source registry; do not download huge datasets or start training before license and hardware review.

## 20. Revision 4 — executable cross-track delivery contract

This section supersedes the lightweight registry and experiment tracking choices in sections 3, 19.2 and 19.8. MLflow and DVC are the default MLOps tools; FiftyOne and CVAT are the dataset inspection and annotation tools. Retain TensorBoard only as an optional training visualization. Do not create a competing custom registry. Existing JSON reports remain portable evidence and are logged as MLflow artifacts. The following is a proposed implementation contract, not a claim of installed software. Resolve exact compatible versions in OP.1, commit locks and document licenses. All commands are proposed POSIX commands; verify against pinned versions. No mandatory hosted service.

### 20.1 Exact dependency graph and shared handoffs

The table is a scheduling contract. Prerequisites are hard unless explicitly optional. The linked ML/VL/OP packages must supply their relevant artifacts before the SYS gate closes; conditional training can be closed as skipped with baseline evidence. Optional VLM and WMS work does not block basic search or core UI; it blocks the corresponding enabled feature release. A listed successor may have additional prerequisites. Parallel spikes may run in isolated environments, not mutate shared schemas before their gates. J.1 authorization must precede any LAN exposure, including earlier demos. K.1 test set is frozen early; final scoring is delayed until release candidate freeze.

| SYS | Hard predecessors | Linked packages | Required handoff | Unlocks |
|---|---|---|---|---|
| A.1 | - | ML.1,VL.1,OP.1 | baseline inventory; source and model candidates; environment lock | A.2 |
| A.2 | A.1 | OP.1 | reproduced baseline, dependency lock and failure log | A.3 |
| A.3 | A.2,ML.1 | ML.2 | frozen split and fixture manifest | B.1,C.1,E.1 |
| B.1 | A.3 | OP.2 | local RTSP fixture with checksum | B.2,B.3 |
| B.2 | B.1 | OP.2 | source lifecycle and credential redaction | B.3 |
| B.3 | B.2 | OP.2 | independent archive and segment manifest | B.4 |
| B.4 | B.3 | ML.3,VL.2 | PTS/UTC evidence and sample lineage | B.5,D.1,E.2,VL.3 |
| B.5 | B.4 | OP.2 | durable job contract and recovery test | E.2,F.4,VL.4 |
| C.1 | A.3 | ML.4,OP.3 | offline inference runtime smoke | C.2 |
| C.2 | C.1 | ML.4 | adapter parity and class map | C.3 |
| C.3 | C.2,ML.2 | ML.4,ML.5,OP.3 | approved baseline or trained detector release | D.1 |
| D.1 | C.3,B.4 | ML.6 | tracking regression and versioned thresholds | D.2,D.3 |
| D.2 | D.1 | OP.4 | versioned zones and geometry tests | D.3 |
| D.3 | D.2 | ML.6,VL.3,OP.4 | event truth and provenance | D.4 |
| D.4 | D.3 | OP.4 | observation and crop manifests | E.2,VL.4 |
| E.1 | A.3 | ML.7,ML.8 | approved encoder and embedding contract | E.2,E.3 |
| E.2 | E.1,D.4,B.5 | VL.4 | periodic index and optional captions | E.4 |
| E.3 | E.1 | OP.5 | pgvector schema and exact retrieval | E.4 |
| E.4 | E.2,E.3 | OP.5 | backfill and atomic version switch | F.2 |
| F.1 | A.3 | ML.9 | typed query plan and scope | F.2 |
| F.2 | F.1,E.4 | VL.5 | independent ranked channels | F.3 |
| F.3 | F.2 | OP.6 | RRF and deduplicated intervals | F.4 |
| F.4 | F.3,B.5 | OP.6 | durable search and cancellation | F.5 |
| F.5 | F.4,ML.9 | OP.6 | real footage search baseline and ablation | G.2,I.2 |
| G.1 | VL.2,VL.3 | VL.6,OP.7 | independent verification benchmark | G.2 |
| G.2 | G.1,F.5 | VL.6,ML.10,OP.7 | bounded verified search and fallback | G.3,I.3 |
| G.3 | G.2 | VL.7 | reference image and grounded coordinates | I.3 |
| H.1 | D.3 | ML.11 | normalized scan contract | H.2 |
| H.2 | H.1 | ML.11,OP.8 | association benchmark and abstention | H.3 |
| H.3 | H.2 | OP.8 | replay and connector boundary | I.4 |
| I.1 | A.3 | OP.9 | design and API contract audit | I.2 |
| I.2 | I.1,F.5 | ML.12 | search lifecycle UI | I.3 |
| I.3 | I.2,F.5 | VL.6,VL.7 | playback and explicit verification state | I.4,I.5 |
| I.4 | I.3,D.2 | ML.12,OP.9 | camera/zone/investigation feedback | I.5 |
| I.5 | I.4 | OP.9 | operator E2E and feedback permissions | K.3 |
| J.1 | A.3 | OP.9 | auth and media scope enforcement | J.2,K.2 |
| J.2 | J.1,F.5 | OP.10 | offline Compose deployment | J.3,J.4 |
| J.3 | J.2 | OP.10 | restore and retention proof | K.2 |
| J.4 | J.2 | OP.10 | metrics and CI failure gates | K.2 |
| K.1 | A.3,ML.9 | ML.13 | frozen independent pilot suite | K.3 |
| K.2 | J.3,J.4,B.4 | ML.13,OP.11 | physical camera and soak evidence | K.3 |
| K.3 | K.1,K.2,I.5,F.5 | ML.13,OP.11 | signed release decision and rollback manifest | pilot |

### 20.2 Unified tracker and artifact protocol

Create docs/warehouse/tracker.yaml and validate it in CI. Each record: id, track, title, depends_on[], optional_depends_on[], owner, status (not_started/ready/in_progress/blocked/passed/skipped_conditional/failed), acceptance[], artifacts[], evidence_commit, decision_ref, blocker, next_action. No cycles; all IDs resolve; passed requires evidence and passing hard predecessors; skipped_conditional requires decision and baseline report. A shared gate is a record with dependencies on all participating packages, not a manually checked box. Implement `python scripts/validate_milestones.py --tracker docs/warehouse/tracker.yaml` with cycle detection, missing-artifact and invalid transition tests. Never mark future work done. Store large artifacts by immutable URI plus SHA256, not in Git. Use UTC, schema_version, git_sha, dataset_id, model_version, config_hash, created_at in every report. Evidence paths: docs/warehouse/milestones/<id>.md, reports/<id>/<run_id>/metrics.json, predictions.jsonl, errors.jsonl, environment.json, decision.md; large reports stored in approved artifact store. Keep no secrets or raw customer footage in logs.

### 20.3 MLOps infrastructure — precise implementation

**OP.1.1 environment:** inspect Python/Node/OS/CPU/GPU, Docker and available disk; record actual versions. Separate ml/pyproject.toml or requirements lock from backend requirements. Pin MLflow, DVC, FiftyOne, PyTorch, RF-DETR, OpenCLIP, Transformers, PEFT and runtime dependencies only after isolated import and smoke tests. Use CPU profile by default; GPU profile explicit. Record lock checksum and pip check. Test fresh environment recreation and offline runtime after prefetch. No CUDA dependencies in API container.

**OP.1.2 MLflow:** add compose profile mlops with internal tracking server, separate PostgreSQL database/role from app, persistent artifact volume and restricted network. Use pinned MLflow image or reproducible Dockerfile. Configure backend store URI via secret, artifact root via persistent local volume, tracking URI via environment. Verify exact server flags against installed version (artifact proxy versus direct filesystem access); prefer server-proxied artifacts so clients do not need host paths. Bind localhost for developer access; no public endpoint, require authenticated gateway before shared access. Run DB migrations with backup, health check and restart persistence test. Smoke: create experiment frameflux/detection, log params, metric, small artifact, reload after restart; register compatible model artifact, retrieve by version, verify hash. If native MLflow flavor cannot represent ONNX/GGUF/adapter, log a packaged artifact with manifest and tested loader; registry references approved package, not arbitrary executable code. Never deserialize untrusted model artifacts.

**OP.1.3 DVC:** initialize once after inspecting existing Git/DVC config; create ignored data/cache directories and local filesystem remote outside repo. Proposed commands: dvc init; dvc remote add -d local /approved/path; dvc add data/warehouse_v1; dvc push; dvc pull. Replace placeholder with actual approved path. Commit .dvc metadata, dvc.yaml, dvc.lock, params.yaml and .gitignore, never data or credentials. Remote credentials local-only. Test clean checkout + dvc pull reproduces manifest hashes; test missing remote fails explicitly. Separate public and restricted datasets/remotes; no customer data in Colab or public remote without authorization.

**OP.2.1 pipeline:** define DVC stages acquire_public, normalize, validate, split, build_detection, build_pairs, build_clips, evaluate_baseline. Each declares script/config/input dependencies and output manifest; no hidden network calls in validation. Training stages opt-in and separate from routine dvc repro; expensive GPU work never auto-runs in CI. Use dvc metrics for portable summaries, MLflow for experiment history. Record DVC lock hash in MLflow tags. Re-run preprocessing twice on small fixture; compare sorted manifest hashes. DVC cache is not a backup; test restore from remote.

**OP.2.2 FiftyOne:** import normalized COCO and predictions into local dataset with sample_id, split, source_group, ground_truth, prediction, model_version, error_slice. Use dataset views for small objects, false positives, false negatives, duplicates and low-confidence examples; export reviewed sample IDs, not ad hoc mutated labels. Pin compatible FiftyOne/MongoDB runtime; isolate from app DB, restrict UI to local access. Test import/export roundtrip and deletion. **OP.2.3 CVAT:** deploy official pinned Compose separately; create project taxonomy and tasks by split group, import draft annotations, assign review, export COCO/track formats, validate and version via DVC. Never edit frozen test labels without new benchmark revision and independent review. Test one complete annotation roundtrip including frame mapping and ignored regions.

**OP.3.1 experiment logging:** experiments frameflux/detection, frameflux/tracking, frameflux/embeddings, frameflux/retrieval, frameflux/vlm. Run tags: git_sha, dvc_lock_hash, dataset_version, split_hash, config_hash, hardware, seed, parent_model, license_review, purpose. Params: preprocessing, resolution, batch, effective batch, LR, epochs, optimizer, thresholds, runtime, quantization. Metrics: train/val curves, per-class and slice scores, latency, peak memory, throughput. Artifacts: config, environment, evaluation predictions, confusion matrix, error slices, model manifest, checksums, export parity. Never log raw restricted footage. Test run retrieval and reproducibility from logged config.

**OP.3.2 registry:** registered families frameflux-detector, frameflux-embedder, frameflux-vlm; tracker and query planner are versioned configs, not fake trained models. Immutable model versions, aliases candidate/champion/previous (verify alias support in pinned MLflow). Approval record includes reviewer, benchmark revision, quality and latency gates, license, artifact hash and rollback target. Runtime resolves explicit version from release manifest, not mutable alias at every request. Alias promotion is not deployment. Export approved package to local model store, verify SHA256 at startup, fail closed on mismatch. Test candidate rejection, previous-version restore and missing artifact.

**OP.4–OP.7 provenance:** add model_release_id, detector_version, tracker_config_hash, encoder_version, caption_model_version, prompt_version, sampler_version and query_config_hash where relevant; use additive migrations, avoid duplicating large metadata on every row by referencing immutable release table. Existing observations retain old versions or explicit unknown. Search jobs pin release snapshot at submission. Embedding changes create new namespace; backfill coverage and shadow compare before atomic activation. Caption changes version text index and retain provenance. VLM prompt or quantization changes count as release changes. Test concurrent search during cutover and rollback; no cross-version vector comparison.

**OP.8–OP.9 feedback:** persist feedback ID, authorized actor, result/evidence ID, release snapshot, reason, review status, consent scope and retention deadline. Queue state submitted/reviewed/approved/rejected/exported/deleted. Only approved examples enter DVC dataset revision; no automatic training. Audit export and deletion; invalidate derived artifacts according to retention policy. CVAT task creation uses approved manifest, not direct unrestricted archive access.

**OP.10 deployment and monitoring:** Compose profiles core, mlops, annotation, gpu; optional services never block core health. Use persistent volumes, resource limits, health checks, internal networks, non-root where supported, secrets and pinned images. CI: lint, typecheck, unit tests, migrations, tiny dataset validation, adapter contract, offline smoke, fixture retrieval regression, artifact checksum and tracker validation. GPU training is manual approved workflow; no automatic model promotion. Prometheus metrics with bounded labels: inference_requests_total{model_family,status}, inference_duration_seconds, queue_depth{kind}, dropped_frames_total, archive_gap_seconds, model_load_failures_total, index_coverage_ratio, verification_abstentions_total. No camera IDs or queries as unbounded labels. Grafana dashboards for ingestion, detector, embeddings, VLM, jobs, storage and release versions; alert on sustained backlog, recording gaps, OOM, disk pressure and repeated failures using measured baseline thresholds. Monitor drift proxies (class frequency, confidence, image quality, retrieval feedback) not claimed ground-truth accuracy. Test alerts with synthetic faults, restore from backup and rollback without losing recordings.

**OP.11 release:** immutable release manifest includes app commit, DB schema revision, detector/encoder/VLM version and hashes, tracker/query/prompt/sampler configs, dataset and benchmark versions, runtime images, measured gates, feature flags, previous release and approval. Stage shadow/canary on authorized replay or pilot camera, compare latency/coverage and error slices; approve manually. Rollback swaps model package/config and embedding namespace atomically; preserve archive and audit trail. Re-evaluate after drift or material model/config changes; never train on final test. Record model card and dataset card.

### 20.4 Fine-grained ML and VLM task checklist

Every item below is an independently testable task within the parent work package. Implement in order; write exact commands and actual output to the parent report. Proposed paths may be reconciled with existing modules, not silently duplicated.

| Task | Input → implementation → output | Acceptance |
|---|---|---|
| ML.1.1 | Existing assets → inventory weights, clips, annotations → sources.yaml | hashes and provenance present |
| ML.1.2 | Candidate sources → license/terms review → approved/rejected list | no unclear assets in training |
| ML.1.3 | Approved URLs → resumable acquisition and safe extraction → DVC raw manifest | checksum and path traversal tests |
| ML.2.1 | Source labels → taxonomy mapping with ignore policy → taxonomy.yaml | unknown labels not negatives |
| ML.2.2 | Raw annotations → COCO normalization → normalized manifest | dimensions, boxes, IDs valid |
| ML.2.3 | Normalized samples → exact/near duplicate review and group split → split manifest | zero group overlap |
| ML.2.4 | Split manifest → independent review and freeze → benchmark revision | immutable test hash |
| ML.3.1 | B.4 archive → timestamped frame extraction → frame manifest | PTS/UTC roundtrip |
| ML.3.2 | Frames → FiftyOne error/diversity views → sample selection | reproducible IDs |
| ML.3.3 | Selected frames → CVAT review/export → versioned labels | roundtrip and audit |
| ML.4.1 | Approved models → common adapter/preprocessing → baseline predictions | same test harness |
| ML.4.2 | Predictions → COCO metrics and slices → MLflow runs | per-class and small-object scores |
| ML.4.3 | Runtime → warm/cold latency and memory benchmark → candidate decision | measured hardware and budgets |
| ML.5.1 | ML.4 errors → hypothesis and predeclared gate → training config | validation-only tuning |
| ML.5.2 | Config → tiny overfit and checkpoint reload → smoke report | finite loss and reload |
| ML.5.3 | Approved data → GPU transfer learning → MLflow run/checkpoint | seeds and actual hardware logged |
| ML.5.4 | Checkpoint → held-out comparison → candidate decision | quality/latency tradeoff explicit |
| ML.5.5 | Candidate → ONNX export/parity → registry package | output/class map parity and rollback |
| ML.6.1 | Annotated sequences → tracker metrics → baseline | IDF1/HOTA where labels permit |
| ML.6.2 | Validation errors → threshold sweep → config version | no test tuning |
| ML.6.3 | Events → temporal matching → error propagation report | timestamp and event precision/recall |
| ML.7.1 | Model candidates → pinned preprocessing/tokenizer → encoder contract | dimension and normalization tests |
| ML.7.2 | Reviewed pairs → frame/crop retrieval → baseline runs | Recall@K/MRR and hard negatives |
| ML.7.3 | Baselines → latency/storage comparison → encoder choice | resource budget documented |
| ML.8.1 | Approved samples → reviewed captions and hard negatives → pair dataset | split and false-negative audit |
| ML.8.2 | Baseline gaps → contrastive tuning hypothesis → config | skip if no justified gain |
| ML.8.3 | Pairs → smoke/full training → checkpoint and metrics | reproducible MLflow run |
| ML.8.4 | Candidate → comparison and namespace migration → release | shadow backfill and rollback |
| ML.9.1 | Existing 50 queries → taxonomy and independent labels → benchmark manifest | relevant intervals and negatives |
| ML.9.2 | Retrieval outputs → channel ablation → report | identical scopes and frozen queries |
| ML.9.3 | Final ranking → held-out evaluation → gate evidence | no leakage, per-category results |
| VL.1.1 | Qwen candidates → license/runtime matrix → candidate registry | exact revisions and compatibility |
| VL.1.2 | Public frames/clips → CPU/GPU smoke → latency/memory report | actual video support tested |
| VL.2.1 | B.4 media → ordered frame sampler → frame IDs and transforms | discontinuity and rotation tests |
| VL.2.2 | Sampler → budget sweep → sampling config | no fabricated timestamps |
| VL.3.1 | Clips → independent activity labels → temporal benchmark | positives, hard negatives, ambiguity |
| VL.3.2 | Single/multi-frame inference → comparative metrics → decision | temporal error and hallucinations |
| VL.4.1 | D.4 events + B.5 jobs → caption scheduler → bounded queue | priority, dedup, cancellation |
| VL.4.2 | Sampled frames → structured caption → validated DB record | provenance and schema tests |
| VL.4.3 | Workload replay → throughput and backpressure → enable decision | recording unaffected |
| VL.5.1 | Captions → scoped FTS index → ranked channel | permission/time filters before rank |
| VL.5.2 | F.3 fusion → caption ablation → decision | disable if no benefit |
| VL.6.1 | G.1 benchmark → predicate prompt/schema → verifier adapter | strict enum and frame references |
| VL.6.2 | F.5 candidates → bounded verification → result status | timeout and malformed output fallback |
| VL.6.3 | Hard negatives → false acceptance/abstention/latency → gate | predeclared thresholds |
| VL.7.1 | Grounding labels → coordinate conversion → overlay evidence | exact frame and valid box |
| VL.7.2 | Reference images → encoder retrieval + VLM check → results | no persistent identity assertion |
| ML.10.1 | VL.6 errors → prompt/sampler improvements → baseline rerun | fine-tune only if still inadequate |
| ML.10.2 | Approved video instructions → PEFT smoke → adapter | reload and memory tests |
| ML.10.3 | Adapter → independent evaluation → release or reject | hallucination/grounding regression checked |
| ML.11.1 | Scans/tracks → labeled associations → benchmark | ambiguous and missing cases |
| ML.11.2 | H.2 outputs → association metrics → gate | no invented SKU |
| ML.12.1 | I.3 results → feedback schema and UI → review queue | access and consent tests |
| ML.12.2 | Approved feedback → CVAT/DVC revision → dataset candidate | no automatic training |
| ML.13.1 | Frozen release + K.1 suite → independent scoring → report | per-camera/domain slices |
| ML.13.2 | K.2 soak → drift/resource review → release decision | rollback and limitations |

### 20.5 Shared milestone gates and release tiers

| Gate | Required evidence | Failure action |
|---|---|---|
| S0 reproducibility | A.1–A.3, ML.1–2, OP.1; clean baseline, frozen fixture, MLflow/DVC smoke | block dependent experiments |
| S1 video truth | B.1–B.5, ML.3, VL.2, OP.2; playable timestamped archive, queue recovery, dataset roundtrip | block temporal labels/indexing |
| S2 detector | C.1–C.3, ML.4–5, OP.3; baseline or approved trained package, parity and measured latency | retain existing detector |
| S3 perception | D.1–D.4, ML.6, OP.4; tracking/event regression and provenance | disable unsupported event claims |
| S4 memory | E.1–E.4, ML.7–8, OP.5; compatible vectors, coverage and rollback | keep previous namespace |
| S5 basic search | F.1–F.5, ML.9, OP.6; real indexed footage, scoped retrieval, evidence playback | no polished UI release claim |
| S6 VLM tier | G.1–G.3, VL.1–7, ML.10, OP.7; hard negatives, grounding, latency, fallback; caption channel may be disabled with evidence | basic search only |
| S7 WMS tier | H.1–H.3, ML.11, OP.8; scan replay and human confirmation | disable WMS feature |
| S8 operator | I.1–I.5, ML.12, OP.9; E2E, permissions, feedback review | no operator pilot |
| S9 secure operations | J.1–J.4, OP.10; offline deployment, restore, monitoring and rollback | no LAN pilot |
| S10 pilot | K.1–K.3, ML.13, OP.11; frozen held-out suite, physical camera soak, approval | limited pilot or reject |

Proposed quality thresholds from original sections remain starting targets, not measured outcomes. Before each experiment freeze threshold, denominator, matching rule, latency hardware, sample count and failure policy. VLM initial proposed gates: schema validity >=99%, false acceptance <=10% on independently labeled hard negatives, negative abstention/rejection >=90%, p95 verification <=30s for bounded candidate set on declared target hardware; revise only before final test with documented rationale. Report uncertainty and sample sizes. A failed VLM gate cannot be hidden by disabling verification while marketing the VLM tier. Core retrieval must remain available during VLM outage. WMS and VLM tiers independently enabled; no cross-camera identity or employee scoring.

### 20.6 First execution sequence and merge discipline

Session 1: A.1 inventory only; create tracker skeleton and identify ML.1/VL.1/OP.1 prerequisites. Session 2: A.2 baseline and isolated OP.1 environment smoke. Session 3: A.3, ML.1–2 and frozen fixtures; no large downloads before license review. Then B.1–B.5 while C.1/E.1 isolated spikes proceed after S0. Close S1 before timestamp-dependent training samples. Close S2 before D.1. Close S3 and S4 before F.2. Close S5 before full operator search UI and query-time verifier integration. J.1 may proceed early; no LAN exposure until auth. K.1 dataset freeze early; score once after candidate freeze. Each PR changes one bounded work package or documented shared contract, links tracker IDs and includes tests/evidence. Promote dev → staging → production only after relevant gates and user approval; never auto-promote model weights. Document blockers, exact error, fallback and next action.

### 20.7 Official implementation references to verify during OP.1

https://mlflow.org/docs/latest/ ; https://dvc.org/doc ; https://docs.voxel51.com/ ; https://docs.cvat.ai/ ; https://github.com/QwenLM/Qwen3-VL ; https://github.com/roboflow/rf-detr ; https://prometheus.io/docs/ ; https://grafana.com/docs/ . These are reference entry points, not proof that specific versions or flags have been tested. Record pinned documentation/version and smoke results before implementation.
