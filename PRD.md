# FrameFlux — Warehouse video search

## Current product scope

FrameFlux helps warehouse operators locate inventory movements and review the
footage that supports them. The operator should be able to ask “When did
SKU47 move?” and open a matching video segment. The previous general video
intelligence design below remains an architectural reference. This scope
takes precedence where the two differ.

### Milestone 3 pilot

| Area | Pilot requirement |
|---|---|
| Source | One camera view per query. Analyze a local H.264 MP4 or use the existing native LiveKit camera path. |
| Route | Configure two distinct zones for the camera. The operator selects an origin and a destination at search time. |
| Identity | Import a CSV of scans or record a scan in the UI. Each row links a unique scan ID, SKU and pallet or carton ID to an operator-confirmed origin zone entry. Track IDs are local to a session. |
| Movement | Require a covered origin exit and subsequent destination entry for the same track and session. Stop the match on lost visibility, a coverage break, a competing scan or a return to the origin. |
| Search | Accept a SKU or a simple movement question. Match the SKU exactly, ignoring case. Return the unit, route, source offsets and cited observations. Explain when the evidence is insufficient. |
| Playback | Play the segment starting two seconds before departure and ending three seconds after arrival, within the linked recording. Access follows existing upload retention. Live sessions without recordings still provide observations, with playback unavailable. |
| Observations | Label recorded-video offsets and application timestamps separately. The system has no absolute source clock for an uploaded recording unless a later integration supplies one. |
| Scope | Local, single-operator pilot. Predictive maintenance, automated SKU recognition, continuous recording and building-wide tracking are future work. |

CSV headers are `scan_id,sku,unit_id,entry_event_id`. The observation identifier
comes from FrameFlux, so an external warehouse-management or barcode export
requires an operator association in this pilot. Repeat imports with identical
rows are idempotent. Conflicting associations are rejected.

### Pilot acceptance

- Using a staged or test recording, identify a unit in the origin zone,
  associate a scan, and retrieve its destination observation and clip.
- A different SKU, interrupted track, or covered destination event on another
  track cannot return a matching movement.
- Repeat a scan import, restart the API, and verify that results remain stable.
- Verify uploaded playback, including an expired recording and live footage
  with no retained clip.
- Use LOCO for logistics detection evaluation and a labeled warehouse video
  corpus for tracking and zone timing. A site pilot requires authorized
  footage and a matching scan log. A seeded regression test verifies the
  retrieval contract. Model accuracy and warehouse deployment are separate
  acceptance checks.
- Keep prior performance and hardware gates open until measured or explicitly
  revised. Branch promotion for the warehouse pilot does not certify those gates.

### Future fault review

Join source video with asset-tagged maintenance and fleet records to answer
questions about confirmed forklift faults. Visual stops, collisions and dropped
loads are observations. Mechanical causes require a fault record or equivalent
corroboration.

## General architecture and historical requirements

## 1. Project metadata

Product requirements and technical decisions • v0.1 • 14 December 2026 • Phase 0, pending review
Baseline **mahadbaig2/frameflux** at **52ea847** on main. Audience includes maintainers, contributors and coding agents. This document governs future scope until superseded by a reviewed revision. All implementation is prospective. Review before starting Phase 1.

## 2. Executive summary

Start with one question a developer can answer reproducibly on a laptop. **When did a bicycle become visible, and how confident are we?** Play a consented clip or a webcam feed, track detections across frames, persist confirmed appearances and explain gaps. Video must keep playing when inference stalls. Measure the cost of achieving useful recall before buying acceleration.

Evaluate Roboflow Inference locally against native RF-DETR Nano on identical files. Prefer the native path for the first integrated build if quality and speed are comparable. It avoids a verified package conflict and a frame transport hop. Keep the existing Next.js UI, add one Python backend with a bounded vision subprocess, self-host LiveKit for browser media and use PostgreSQL for events. Add evidence and search only once event quality is measurable.

## 3. Product vision

FrameFlux is open-source infrastructure for continuous machine perception. A session connects time-stamped observations to tracks, events and eventually retrievable evidence. A developer should be able to reuse the same engine from a local script, a stream consumer or a web application. The web product is its first client. No hosted AI account should be necessary to run the core.

## 4. Problem statement

A detector may report a bicycle 100 times, miss it behind a tree and assign a new ID on reappearance. A user needs the interval, source, uncertainty and evidence. Storing every frame increases cost and privacy exposure. Processing every frame in order can leave an otherwise accurate system minutes behind live playback. The hard problems are choosing what to process, maintaining temporal state and showing what the evidence supports.

## 5. Project objectives

1. Deliver a complete single-source workflow with independently measurable media, inference and event behavior (§35).
2. Preserve source time and provenance from capture through replay and search. Every persisted event must resolve to a session and immutable configuration.
3. Keep deployment reproducible on commodity hardware and incremental recurring spend at zero for local use.
4. Establish a benchmark for comparing compute savings against missed events, identity switches and latency.
5. Keep model, transport and storage choices replaceable at narrow boundaries. Demonstrate reuse with the same detector and tracker tests on files and live input.

## 6. Target users

| User | Job | Evidence of success |
|---|---|---|
| Developer integrating video | Start processing and consume stable metadata | Can interpret a session without the UI |
| ML engineer or researcher | Compare models and sampling rates | Can reproduce a run and inspect errors |
| Authorized operator or educator | Follow activity and review changes | Can find a specific event and identify gaps |
| Archive curator, later | Retrieve moments across recordings | Can open a result at the supporting interval |

## 7. Target use cases

Start with an authorized tabletop demonstration or staged bicycle video with known entrances and occlusions. Next, count passes on a sports field, index educational recordings, monitor wildlife visits or compare movement in consented fitness footage. Industrial workflows, retail counts, traffic studies and live content indexing require domain-specific evaluation, rights checks and appropriate controls. Predictions are advisory. Avoid automated decisions affecting people.

## 8. Product principles

Reuse maintained, appropriately licensed components. Before building a substantial component, record the closest existing capability, its measured gap and the simplest test for closing it. Prefer pretrained baselines, explicit uncertainty, local processing, short retention and reversible decisions. Keep each milestone runnable. Protect playback first, discard stale work and expose degraded coverage.

## 9. Functional requirements

| ID | Required behavior | Failure behavior |
|---|---|---|
| F1 | Register a named source with owner, settings and lifecycle. Start or stop one session | Reject duplicate starts and explain permission errors |
| F2 | Preview webcam or play an accepted file. Supply decoded frames to Python | Keep playback independent, show denied, ended or reconnecting state |
| F3 | Select frames, detect classes and track IDs within a session | Report timeout, dropped work or unavailable model separately from empty detections |
| F4 | Draw optional labels, boxes, scores and IDs over original media | Clear expired results on gaps, seek or source change |
| F5 | Confirm appearance and visibility loss across time, persist and page history | Mark interrupted coverage, retry bounded writes and disclose loss |
| F6 | Show input and effective FPS, latency and health. Validate threshold and rate | Reject invalid changes and retain previous valid settings |
| F7 | Later, retain approved evidence, retrieve by time, content and source, cite results | Distinguish expired, absent and uncertain evidence without leaking unauthorized records |
| F8 | Later, configure pipelines and event actions per source | Reject unsafe rules and expose delivery status |

## 10. Non-functional requirements

Playback and stop controls remain usable under saturation. All queues, uploads, retries and storage have explicit limits. Session transitions are idempotent and observable. A local installation must work with cached artifacts and external network disabled after provisioning, subject to Phase 1 validation. Use keyboard-accessible controls, text equivalents for overlays, visible focus and status cues beyond color. Support current desktop Chromium first. Test Firefox, Safari and mobile before promising parity.

## 11. MVP scope

Phases 1–3 deliver F1–F6, one active input at a time, one pretrained detector, one tracker, basic settings, session recovery, event history across restarts and documented local setup. Prerecorded input means browser-selected, bounded local file upload with synchronized playback. The Phase 1 CLI can read a trusted local file directly. Screen sharing is the first optional extension. Line crossing, zones, snapshots and clips must not delay the required path.

## 12. Explicit non-goals

Exclude custom training, custom codecs or tracking algorithms, always-on recording, semantic chat, agents, distributed GPU scheduling, Kubernetes, enterprise tenancy, billing and automation builders from MVP. No biometric identification, face recognition, cross-camera identity or invasive monitoring. No guarantee that an object's disappearance means physical removal.

## 13. Full product scope

Expand sources to mobile cameras, screen capture, local archives, IP cameras via RTSP, OBS via RTMP or WHIP, SRT and justified network formats. Allow named, versioned pipelines with per-source budgets and retention. Extend detection with classification, segmentation, pose, motion, scene transitions, OCR, similarity, trajectories, zones, counting and interactions. Run only enabled modules. Add reviewable clips, track summaries, captions, hybrid retrieval, grounded questions, alerts, session summaries and per-model performance comparisons.

## 14. User journeys

- **Live** — Select camera, grant video permission, preview, start analysis and adjust confidence. Watch IDs and appearance events. Disconnect briefly. Playback resumes with a visible gap and fresh tracking state. Stop releases the device.
- **File** — Select an authorized MP4, review size and expiry, wait for validation, then play. Pause suspends processing. Seek starts a new analysis session at the selected time. Select an event to review its offset while the file exists.
- **Review** — Reopen the application, filter events by source and time and inspect confidence, configuration and missing intervals. Expired media leaves a clear status until metadata itself expires.
- **Later** — Ask “When was a red bicycle last visible?” Filter accessible sessions, inspect ranked frames and open the relevant clip. If only a bicycle class is known, qualify the color claim or abstain.

## 15. Feature priorities

| Priority | Deliverable | Exit signal |
|---|---|---|
| P0 | F1–F6, diagnostics, bounded processing, local guide | Phase 3 gates pass |
| P1 | Screen sharing, zones, lines and F7 evidence | Correct geometry and verified deletion |
| P2 | Search, assistant and adaptive compute | Retrieval and efficiency gates pass |
| P3 | F8, protocol expansion, advanced ML | A documented use case and measured benefit |

## 16. System architecture

```mermaid
flowchart LR
  B[Next.js browser client] <-->|REST and WebSocket| A[FastAPI]
  B <-->|WebRTC| L[LiveKit]
  L --> V[Python vision process]
  B -->|Upload| A
  A -->|Controls and file references| V
  V -->|Observations and events| A
  A --> P[(PostgreSQL)]
  A --> S[(Private files)]
  V --> D[Local detector]
```

The API owns authorization, lifecycle, durable writes and client delivery. A supervised child owns decoding, detection, tracking and temporal state. A crash ends the processing epoch. No video travels through the metadata socket. The browser previews its local track directly and remote viewers can subscribe separately.

```mermaid
flowchart TB
  subgraph Media
    M[Camera or file] --> T[LiveKit or file decoder]
    M --> P[Original playback]
  end
  subgraph Intelligence
    Q[Latest frame] --> I[Detector and tracker] --> E[Temporal rules]
  end
  subgraph Control
    C[API and settings] --> H[History and health]
    H --> U[Timeline and overlay]
  end
  T --> Q
  C -->|Session policy| Q
  E --> H
  I -->|Transient predictions| U
```

## 17. Media processing architecture

```mermaid
flowchart LR
  A[Authorized source] --> B[Decode and timestamp]
  B --> C{Due for sampling?}
  C -->|No| X[Count skip]
  C -->|Yes| D[Replace waiting frame]
  D --> E[Convert and infer]
  E --> F[Normalize and track]
  F --> G[Overlay metadata]
  F --> H[Temporal events]
  H --> I[(Event log)]
  H -.-> J[Optional evidence and index]
```

**Browser.** Issue scoped room grants server-side. Publish video only, preferably 1280×720 at 30 FPS. Select the expected participant and track SID explicitly. On unpublish, revoke pending work, detach listeners and close the SDK stream. Screen sharing requires a user gesture and its own ended handler.

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as FastAPI
  participant L as LiveKit
  participant W as Vision process
  participant D as Detector
  B->>A: Start authorized session
  A-->>B: Room grant and session ID
  A->>W: Expected publisher and subscribe grant
  B->>L: Publish track
  W->>L: Subscribe to matching track
  loop While connected
    L-->>W: Decoded frame with time and rotation
    W->>W: Sample and replace waiting frame
    W->>D: One selected image
    D-->>W: Predictions
    W-->>A: Normalized tracks and sequence
    A-->>B: Latest metadata
  end
```

Use LiveKit Python rtc.VideoStream with explicit capacity 1. Source code shows zero bypasses the ring eviction limit. Drain asynchronously and run blocking inference outside the RTC callback in a single executor. Keep at most one waiting image beyond the SDK and one active call. Preserve frame ownership until conversion finishes. Request RGB24 or convert I420/NV12 using SDK conversion, respect strides and rotate once. Verify color bars, asymmetric corners and mirrored previews. A 720p RGB frame is 2.76 MB, about 83 MB/s at 30 FPS before copies. Sample before expensive conversions where possible.

**Files.** Propose a 100 MB, five-minute, 1080p maximum, MP4/H.264 video-only fixture for MVP. Validate codec support locally. Serve authorized byte ranges from temporary storage. Use OpenCV VideoCapture with a validated FFmpeg build for constant-rate fixtures. Index from zero and validate presentation offsets against ffprobe. Reject unsupported variable-rate or rotated inputs until reliable PTS handling is proven. Introduce PyAV if exact timestamps or seeking require it. Pace decoding from browser play, pause and position updates, discard lagging frames and reset on seek. No LiveKit republish or server video re-encode for files.

**Lifecycle.** Idle → starting → running → reconnecting or degraded → stopped or failed. Retry transient transport errors with jittered 1, 2, 4 and 8 second waits within a 30-second window. Reauthorize on expiry. Replace the session on track replacement, clock reset or worker restart, link its predecessor and clear overlays. Stop cancels retries and closes tracks, files and child resources. Mark abandoned sessions interrupted after API restart.

## 18. Computer vision architecture

The engine accepts an upright RGB uint8 image, dimensions, session key, sequence and source time. Use fixed-rate sampling at 5 Hz initially, driven by elapsed source time. Never replay a backlog to catch up. Record frames skipped by policy separately from overload, decode failures and inference errors.

Run pretrained COCO RF-DETR Nano at its documented 384-square model resolution using backend preprocessing. Confirm device, class map, confidence semantics, scaling and padding from a golden fixture. Convert BGR file input exactly once. Map predictions to upright source pixels before tracking. Reject invalid boxes and NaNs, clip small boundary excursions and count invalid output. Avoid duplicating backend suppression or preprocessing.

Feed Supervision Detections to one trackers.ByteTrackTracker per session via update(detections). Use a low detector floor compatible with association and apply the user's display threshold separately. Verify thresholds with missed and low-score frames. Update with empty detections on a valid blank sample, never synthesize blanks for skipped inference. Calibrate frame-count buffers against effective FPS. Reset after discontinuity. Track IDs are local associations, never persistent identities. Use Supervision PolygonZone and LineZone after geometry and direction tests.

## 19. Inference backend strategy

The comparison is a design assessment. No weights were executed or timings measured. Compare batch one on identical inputs first. Do not carry multiple runtimes into MVP.

| Candidate | Installation, device and artifacts | Execution, transport and load | Streaming and tracking | Operations, licensing and extension |
|---|---|---|---|---|
| Roboflow Inference Server | CLI-selected CPU or NVIDIA container, public Nano alias subject to image support | Cold image pull and weight cache, warm HTTP calls add encoding, copying and network time. Test endpoint batching | Video workflows can own sampling and ByteTrack. Plain image requests need external state | Strong isolation, inspect server logs and request timings. Apache core with separate enterprise and model terms. Test cached restart |
| Inference Python | CPU inference or inference-gpu environment. Resolve model extras independently | get_model once, infer arrays locally. Measure lazy loads and batch support for chosen backend | Pipeline offers rate control. Stateful Workflow can track. Standalone model calls only detect | Easy model switching and profiling, tight dependency coupling. Same license gates. Offline cache needs proof |
| Native RF-DETR | Base rfdetr, matched torch and torchvision wheels, CPU then CUDA | RFDETRNano once, predict in memory. Measure checkpoint load, warmup, list input and single-frame latency | Own bounded input selection and use standalone tracker. No media server dependency | Direct timings and model control. Apache Nano. Stage checkpoint and auxiliary files, verify offline |
| ONNX Runtime | Validated Nano export plus one CPU or GPU runtime, provider libraries | Load graph once. Measure optimization startup, tensor copies and provider fallback. Batch only with compatible shapes | Application supplies stream policy, preprocessing, postprocessing and tracker | MIT runtime, model terms persist. Local graph enables offline tests. Profile operators and verify output parity |

**Selection procedure.** Try the preferred Inference Server detection path first with the public alias and compare native Nano on the same CPU. Include a stateful workflow only if ordered session affinity, reset, IDs and timing can be demonstrated. Test Python Inference separately if transport dominates. Keep native if it meets §35 and server adds no material quality, operational or latency advantage. Prefer server if native fails and server passes, or if workflow reuse removes substantial custom work within budget. Defer independent ONNX export until profiling identifies model execution as the bottleneck. If neither passes, publish the reduced operating envelope and review before changing targets or model.

**Adapter.** One typed detector with load(model specification), predict(frame) returning detections plus elapsed time and resolved model revision, and close(). Classify timeout, invalid output and missing artifact errors. A workflow returning tracks bypasses standalone association through an explicit capability flag. No model registry service, batching framework or custom RPC protocol. Keep sampling in exactly one place for each input.

## 20. Temporal event architecture

Partition state by session, rule revision and track ID. Use elapsed source time for events. Pause freezes the coverage clock for file playback. Proposed defaults are test parameters.

1. First valid hit creates a tentative track. Confirm on two hits within 600 ms and emit appeared with first-seen and confirmation times.
2. While visible, update last-seen, hit count and score summary. Bridge short misses as possible occlusion. An ID switch may split an event. Never silently join identities.
3. After two seconds of valid observation coverage without a match, emit visibility_lost with last-seen and decision times. A gap exceeding one second between analyzed frames interrupts coverage. Suspend loss decisions and expire uncertain tracks as interrupted on reset or stop.
4. Use an idempotency key comprising session, rule version, track, transition and occurrence sequence. Store once under a unique constraint. Retry with the same key. Persist hit count, mean observed score, gap flag and reason separately from any interpretation.

```mermaid
stateDiagram-v2
  [*] --> Tentative
  Tentative --> Visible: confirmed appearance
  Tentative --> Discarded: insufficient hits
  Visible --> Missing: valid miss
  Missing --> Visible: reacquired
  Missing --> Lost: covered timeout
  Visible --> Interrupted: source gap
  Missing --> Interrupted: coverage lost
  Tentative --> Interrupted: source gap
  Lost --> [*]
  Interrupted --> [*]
  Discarded --> [*]
```

Evidence is an asynchronous side effect, never a wait in the observation loop. Later rules combine library geometry with hysteresis, direction and cooldowns for entry, crossing, dwell, stationary periods, activity and count changes. Require before/after evidence for scene changes. Validate structured triggers and allowlisted actions. Use deduplicated delivery, signed webhooks and bounded retries. Never execute generated code.

## 21. Visual memory architecture

| Layer | Proposed default | Cleanup |
|---|---|---|
| Decoded frames and predictions | Volatile latest values only | Replace immediately, clear on stop |
| Uploaded original | Private during session, no continuous live recording | Delete on stop or after one hour abandoned |
| Event metadata and track summaries | 30 days locally | Daily expiry or earlier user deletion |
| Evidence, Phase 4 opt-in | One sharp representative frame per event, optional 3 s before and 5 s after, seven days | Quota, expiry and parent deletion |
| Embeddings, captions and extracted text | Bound to evidence lifetime | Delete with source and invalidate search caches |
| Diagnostics | Minute aggregates seven days, no images | Roll off daily |

Select by confidence, visibility, sharpness and novelty within a bounded window. For clips prefer original file offsets or a bounded encoded ring with keyframe-aware extraction. Validate codec and alignment before enabling. Cap local retained media at a configurable 2 GB initially. Stop new saves at quota and show a warning. Do not block detection.

```mermaid
flowchart LR
  T[Track updates] --> R[Temporal rule]
  R --> E[(Committed event)]
  E --> G{Retention permits?}
  G -->|Yes| K[Select frame or clip]
  G -->|No| M[Metadata only]
  K --> S[(Private media)]
  S --> V[Versioned embedding]
  V --> I[(pgvector)]
  E --> X[Expiry or deletion]
  X --> D[Revoke access and purge derivatives]
```

Use pending, ready, failed and deleting states. Commit evidence metadata only with a durable object reference and digest before exposing it. Retry incomplete operations idempotently, reconcile orphan files and tombstones after crashes, and enforce access revocation immediately. Sweep abandoned uploads at least hourly. Document backup expiry separately.

## 22. Semantic retrieval architecture

```mermaid
flowchart LR
  Q[Question or example image] --> F[Validate scope and filters]
  F --> SQL[Time and event SQL]
  F --> TXT[Full text captions]
  F --> ENC[Matching text or image encoder]
  ENC --> V[Scoped vector search]
  SQL --> R[Merge and rank]
  TXT --> R
  V --> R
  R --> C[Recheck permissions and expiry]
  C --> E[Evidence with source and offset]
  E --> A[Optional grounded answer]
```

Use SQL for counts, latest occurrence and zone conditions. Avoid counting frames as unique objects. For appearance queries compare SigLIP and CLIP on held-out pairs. Store encoder revision, preprocessing, dimension and normalization. Never compare across incompatible spaces. Start with exact cosine distance over authorized, filtered evidence. Add HNSW only after measuring filtered recall, build memory and latency. Combine ranked lists using reciprocal rank fusion, deduplicate overlapping intervals and return source, timestamp, confidence and playable evidence.

For “what changed?” compare two covered intervals and disclose gaps. A later local Qwen-VL candidate sees only authorized top results. Require citations to valid event or evidence IDs. Separate visible observations, classifier predictions, inferred explanations and unknowns. Abstain when coverage or support is missing. Treat OCR and captions as untrusted data. No tool actions from answers. Use a deterministic retrieval sequence until branching and recovery justify orchestration.

## 23. Frontend architecture

Retain root App Router, strict TypeScript and Tailwind. Server-render the shell and initial history where appropriate. Keep device permissions, room lifecycle, sockets and Canvas inside client components. Do not cache private stream state in shared page output. Use the LiveKit JS client directly. Add React Components only for needed controls. Use React state and refs for ephemeral frame data, Zod at untrusted boundaries and TanStack Query when paging and invalidation justify it. Avoid per-frame React tree updates.

| Surface | Required information and actions |
|---|---|
| MVP source controls | Add webcam or file, permission status, start, stop, reconnect and settings |
| MVP workspace | Original video, overlay toggle, track list, processing health, FPS, latency and coverage warning |
| MVP timeline | Chronological events, confidence, source and time filters, inspect event and available media |
| Later overview and analytics | Active sessions, storage, errors, event rates, drops, resources and model comparisons |
| Later explorer, search and assistant | Filter categories, review clips and keyframes, follow citations, display uncertainty |
| Later pipeline editor and settings | Versioned stages, zones, thresholds, budgets, privacy, credentials and retention |

Use compact typography, stable video geometry, restrained colors, accessible controls and explicit loading, empty, stale and error states. Keep video visible during configuration. Adopt individual shadcn/ui components or Recharts only for concrete needs. Introduce Zustand only if independent panels require shared mutable state.

## 24. Backend architecture

Use FastAPI with one Uvicorn worker for the local session owner. Pydantic validates inputs, SQLAlchemy 2 async sessions with psycopg 3 handle short transactions, Alembic owns migrations. No database transaction spans inference. Keep pure tracking and event modules independent of HTTP and persistence. Spawn a child using a fresh process context for native libraries. Send small typed control and result messages through bounded local IPC.

Maintain one replaceable prediction per subscriber. Separate event queue capacity 100 with acknowledged sequence numbers and bounded retries. If full, mark processing degraded, count lost events and signal a history gap. Keep preview live. Acknowledge durable events after commit. Heartbeats every two seconds, declare worker unhealthy after three missed beats. Allow one automatic restart with a new session before surfacing a persistent fault. Distributed ownership requires leases and recovery tests before scaling API replicas.

## 25. Data architecture

```mermaid
erDiagram
  USER ||--o{ SOURCE : owns
  SOURCE ||--o{ CONFIG : versions
  CONFIG }o--|| PIPELINE : selects
  PIPELINE }o--|| MODEL : uses
  CONFIG ||--o{ SESSION : starts
  SESSION ||--o{ TRACK : summarizes
  SESSION ||--o{ EVENT : records
  TRACK o|--o{ EVENT : concerns
  SESSION ||--o{ METRIC : aggregates
  EVENT ||--o{ EVIDENCE : supports
  EVIDENCE ||--o| KEYFRAME : depicts
  EVIDENCE ||--o| CLIP : spans
  EVIDENCE ||--o{ EMBEDDING : indexes
  SOURCE ||--o{ RULE : triggers
  MODEL ||--o{ EVALUATION : measures
  WORKSPACE ||--o{ MEMBERSHIP : contains
  USER ||--o{ MEMBERSHIP : joins
  WORKSPACE o|--o{ SOURCE : scopes
```

**MVP physical schema.** Sources carry UUID, local owner, type, display name and status. Store immutable configuration revisions as validated JSONB with model digest, pipeline, thresholds and retention. Sessions reference a revision and include start, stop, predecessor, time base and termination reason. Events include UUID, session, sequence, optional track reference, rule, type, source interval, UTC commit time, score summary and idempotency key. Track summaries can reside in events. Use a single local principal, transient metrics and embedded model specifications until separate tables serve a query.

Index sessions by source and descending start, events by session and sequence, type and time, plus expiry. Use unique session sequence and transition keys. Page with stable cursors. Later normalize tracks, models, pipeline stages, evaluations and minute rollups. Store private object keys, hash, size, MIME type and offsets outside image bytes. Enforce one evidence subtype. Add GIN for full text and a separate vector index per compatible encoder space. Add workspace membership and scoped foreign keys before shared deployment.

## 26. API architecture

Base path /api/v1 on FastAPI, proxied under the same origin where practical. Use JSON except multipart upload and authorized media responses. Pydantic schemas generate OpenAPI. Keep the TypeScript contract synchronized with fixtures in CI.

| Endpoint | Behavior |
|---|---|
| POST /uploads | Bounded validation and temporary owner-scoped handle. Reject size with 413 and unsupported media with 415 |
| GET or POST /sources | List accessible sources or create a named webcam or file source |
| GET or PATCH /sources/{id} | Read configuration or create a revision with optimistic version check. Changes apply next session |
| POST /sources/{id}/sessions | Idempotency key required. Return 202, session ID and starting status. Conflict on competing live start |
| GET or DELETE /sessions/{id} | Inspect health or stop idempotently, preserve event history |
| POST /sessions/{id}/grant | Mint short-lived room-scoped permissions for authorized participant |
| POST /sessions/{id}/playback | Apply ordered play or pause with media position. Seek creates successor session |
| GET /events | Filter by source, session, type, UTC range or source offset. Opaque cursor, default 50, maximum 100 |
| GET /sessions/{id}/media | Authorized temporary file with byte-range support while available |
| GET /health/live, /health/ready, /metrics | Process liveness, dependency status and restricted counters |
| Later /models, /pipelines, /rules | List approved capabilities and version validated configurations |
| Later /evidence/{id}, /clips/{id}, POST /search | Recheck ownership and retention before access or ranked retrieval |

Use bounded schema fields, UUID references, rate 1–15 Hz and display confidence 0–1. Return stable error code, safe message, request ID and retryability. Use 401 for missing authentication, 404 for inaccessible objects, 409 for conflicting state, 422 for invalid configuration and 503 for unavailable dependencies. Avoid retrying non-idempotent operations blindly.

## 27. Real-time communication contracts

One authenticated WebSocket per selected session at /api/v1/sessions/{id}/live. Validate origin and session ownership before upgrade. Negotiate schema version and send status, prediction, metric, gap and committed-event messages. Predictions are disposable. On reconnect fetch durable history after last event cursor and discard duplicate IDs. Use transport ping and bounded exponential reconnect. Example synthetic payload follows.

```json
{
  "v": 1, "type": "prediction",
  "stream_id": "61392136-21f2-49ac-945f-858ed6b7bf57",
  "session_id": "71a66d20-c845-44da-82db-5d4b24266d15",
  "frame_id": 150, "source_us": 5000000, "time_base": "file_pts",
  "processed_at": "2026-12-14T12:00:05.090Z",
  "inference_ms": 68, "worker_age_ms": 90,
  "width": 1280, "height": 720, "rotation_applied_deg": 0,
  "model_id": "rfdetr-nano", "model_version": "example-revision",
  "config_revision": 3,
  "objects": [
    {"class_id": 1, "label": "bicycle", "confidence": 0.91,
     "xyxy": [0.12, 0.24, 0.51, 0.77], "track_id": "7"}
  ]
}
```

- Frame IDs increase at intake within a session, including skipped frames. Empty objects means analyzed and empty. A failed inference sends status instead. Track ID is nullable before association. Use the resolved class map and immutable artifact revision in real messages.
- Normalize corners to [0,1] from upright top left, x right and y down, with exclusive right and bottom edges. Width and height are upright source pixels. Undo model padding first. For contain mode multiply by the smaller viewport/source ratio then center with half the unused width and height. Use the larger ratio for cover and clip overflow. Mirror preview and boxes together, scale Canvas backing pixels by device pixel ratio and recalculate on resize.
- File source_us is presentation time relative to media start. Live source_us is SDK timestamp_us relative to first valid sample, time_base live_relative. Record raw origin separately. If unavailable, use worker monotonic receipt with time_base arrival and mark degraded. processed_at is UTC completion for audit. Use monotonic differences for durations. Never subtract SDK time from browser wall time.
- Use requestVideoFrameCallback mediaTime for files. Hold only the latest future result, reject results more than 250 ms behind playback. For live video, test shared RTP or capture markers before mapping clocks. Otherwise label approximate, estimate worker-to-browser age using periodic clock-offset probes with RTT uncertainty, and validate with a burnt-in timecode. A local preview may lead a remote subscription. Do not assume equal RTP clocks.
- Drop wrong-session, duplicate or decreasing IDs. Clear live boxes after 500 ms estimated age including worker time, transit and display residence. With unknown transit, cap residence by remaining worker-age budget, label alignment unverified and hide on stalled socket. Clear immediately on seek, disconnect or clock discontinuity. Measure actual skew independently.

## 28. Technology stack

**Observed repository.** Default page and layout under app/, public SVGs, npm package-lock.json, Next 16.5.1, React and React DOM 19.3.1, TypeScript ^5 strict with root @/* alias and ES2017 target, Tailwind and its Turbopack loader 4.3.3, ESLint ^10. next.config.ts enables cacheComponents, partialPrefetching and experimental agentFeedback. Scripts are dev, build, start and lint. No test script, Python service or infrastructure yet. Preserve npm and read installed Next guides per AGENTS.md before coding.

**Proposed sequence.** Phase 1 uses uv, Python 3.11, NumPy, OpenCV, Supervision, Trackers, one detector and pytest. Phase 2 adds LiveKit server, JS and Python RTC clients, server-side token SDK, FastAPI, Uvicorn, Pydantic, Canvas and WebSocket. Phase 3 adds PostgreSQL 17 candidate, SQLAlchemy, psycopg, Alembic, Compose, Ruff, type checking, Playwright and GitHub Actions. Phase 4 adds pgvector and one separately locked embedding stack. Start with structured logs and built-in counters. Add Prometheus, Grafana and OpenTelemetry only when dashboards or cross-process diagnosis justify them.

## 29. Technology compatibility matrix

Research snapshot **14 December 2026**. “Declared” means published metadata, “source” means inspected upstream files, “observed” means repository or machine inspection. None implies a solved lockfile, successful import, working hardware or measured throughput. See §47 for evidence. Registry versions are comparison points, not approved pins.

| Pair | Evidence and finding | Validation required |
|---|---|---|
| Next and Node | Observed lock requires Node >=20.9.0. Cloud Node 24.22.3 satisfies that bound | npm ci, lint, production build and hydration tests |
| React and LiveKit | Declared components-react 2.9.26 accepts React and DOM >=18, client ^2.20.1. Client 2.26.3 fits | Check tslib and optional peers, permissions and actual browsers |
| Python | Declared Inference and inference-gpu 1.10.1 require >=3.11,<3.15. rfdetr 1.13.2, supervision 0.33.3 and trackers 2.7.1 require >=3.10. livekit 1.3.0 requires >=3.9. FastAPI 0.168.1 and ORT 1.32.0 require >=3.11 | 3.11 is a common candidate. Cloud default is 3.12.14. Resolve wheels per OS and architecture |
| **Inference and Trackers** | **Incompatible declarations.** Inference requires supervision >=0.30.6,<0.31.0 while Trackers requires >=0.31.0. Native rfdetr accepts >=0.29.0 | Isolate server or use native Nano. Never force resolver overrides |
| NumPy and validation | Inference requires NumPy >=2,<2.4 and Pydantic >=2.8,<2.13. Trackers needs NumPy >=2.0.2, LiveKit >=1.26. FastAPI needs Pydantic >=2.9 | Intersections alone cannot resolve the Supervision conflict. Check binary ABI and imports |
| OpenCV | Inference declares both opencv-python and opencv-contrib-python >=4.8.1.78,<4.14. Trackers requires opencv-python >=4.8.0. rfdetr stream extra adds headless | Shared cv2 namespace risks overwritten files. Use one standard wheel in native path, omit stream extra. Inspect upstream container separately |
| Torch | rfdetr declares torch >=2.2 and torchvision >=0.17. Independent minima do not form a tested pair | Select matching official wheel family for CPU or driver, test torchvision operators, memory and device |
| ONNX | Inference on 3.11 constrains corresponding runtime >=1.15.1,<1.22.0. Latest 1.32.0 is outside. ORT CUDA table lists 1.20.x CUDA 12.x with cuDNN 9 | One runtime variant per environment. Match CUDA, driver and cuDNN major. Log providers and profile actual placement |
| RF-DETR | Source documents RFDETRNano, alias rfdetr-nano, public COCO access without key and Supervision conversion | Verify exact image route, weight digest, input layout, initial download and network-disabled restart |
| Tracking | Source documents ByteTrackTracker.update and Workflow ByteTrackerBlockV1 | Check reset, frame order, ID stability and confidence handling. Run only one |
| LiveKit | Source exposes VideoFrameEvent timestamp_us, rotation, VideoStream capacity and VideoFrame.convert with RGB24, RGBA, I420 and NV12 formats | Verify installed SDK revision, copies, timestamps and reconnect across OS |
| PostgreSQL | pgvector upstream HEAD specifies PostgreSQL 15+ and vector HNSW up to 2,000 dimensions | Verify exact extension version, dimension, migration privileges and index plans |
| Platform | Linux CPU baseline. Docker Desktop documentation describes NVIDIA GPU support via Windows WSL2 backend | Test Windows browser to WSL2 ICE, firewall, mounted files, driver and container access. Native Windows wheel parity unknown |

Release review found RF-DETR 1.13.2 checkpoint and export fixes, Trackers 2.7.1 ByteTrack changes, Supervision 0.33.3 annotation changes, Inference 1.10.1 performance changes, LiveKit server v1.14.0 security and input limits and MediaMTX v1.22.1 WebRTC fixes. Recheck releases before pinning. Do not extrapolate upstream speed claims. RF-DETR and Inference documentation even differ on Nano parameter count. Identify the artifact by digest.

## 30. Build versus reuse

| Reuse | FrameFlux responsibility |
|---|---|
| Browser capture, LiveKit SFU, SDK decoding and grants | Source ownership, session state and frame selection |
| FFmpeg, OpenCV, optional PyAV | Input limits, time mapping and evidence policy |
| Inference Workflow or native pretrained detector | Thin adapter, provenance and benchmarks |
| Trackers, Supervision geometry and annotation utilities | Temporal confirmation, uncertainty, deduplication and normalized browser overlays |
| Existing auth provider, FastAPI, Pydantic | Scoped permissions and application contracts |
| PostgreSQL, full text, pgvector, pretrained encoders | Evidence lifecycle, ranking and citation verification |
| Existing queues and framework rate controls where suitable | Backpressure limits and overload policy. No custom distributed queue |
| MediaMTX later for protocol conversion, HLS.js only for HLS | Source validation and gateway configuration after direct ingest evaluation |

## 31. Dependency isolation strategy

Maintain npm lock and independent uv projects or locks for API and vision. Keep the comparison server in its vendor container. Native vision uses base rfdetr without streaming extras, one OpenCV distribution and a matched Torch pair. Do not install Inference in that environment. Keep optional ONNX, embedding, VLM, research and training dependencies outside it.

Resolve on clean Linux CPU first, inspect dependency trees, check wheels and licenses, run import and one-frame tests, then freeze exact versions, hashes and image digests. Repeat for CUDA in a separate profile. Verify cold download and warm offline use with empty credentials. Record required cache files and outbound requests. Never bundle restricted weights or disable verification. CI should fail on drift or two cv2 providers in the native lock.

## 32. Deployment architecture

```mermaid
flowchart TB
  B[Browser on host] --> N[Next.js host process]
  B --> A[FastAPI host process]
  subgraph Host
    N
    A --> W[Vision child CPU or GPU]
    W --> C[(Model cache)]
    A --> F[(Private media)]
  end
  subgraph Compose
    L[LiveKit single node]
    P[(PostgreSQL volume)]
    R[Optional Inference Server]
  end
  B <-->|WebRTC| L
  L --> W
  W -.-> R
  A --> P
```

Use host development for debugging and device access. The browser owns the webcam. Compose manages long-lived dependencies. Run LiveKit natively if bridged ICE addressing fails. Upstream sample uses 7880 signaling, 7881 TCP and 50000–60000 UDP. Configure a deliberate reachable range or supported UDP mux and advertise the correct address. Test restrictive NAT and TURN before remote deployment. Keep admin, inference and database ports private. Single-node baseline needs no distributed coordination.

Future runbook should check environment and licenses, restore locks, start dependencies, migrate, warm model, launch API and UI, verify readiness and run a fixture. Stop sessions before shutdown. Test database backup and restore with object manifest reconciliation. Public demo should default to prerecorded results and disposable metadata, with explicit on-demand live sessions only under a spend cap. No permanent GPU.

## 33. Repository structure

Keep app/, public/, root configuration and npm files in place. Add components/, features/ and lib/ at root when shared code exists. No src migration. Proposed future layout follows.

```text
app/                       routes and layouts
features/                  streams, timeline, search
backend/app/               api, auth, sessions, database, migrations
vision/                    sources, adapters, tracking, events, engine tests
contracts/                 versioned message fixtures
ml/                        evaluation, experiments, justified training
benchmarks/                manifests, runners, reports
infrastructure/            service configuration
docs/                      decisions, operating guides
docker-compose.yml         local dependencies
.env.example               names and safe defaults only
```

Create paths only when used. Keep datasets, local uploads, credentials, model caches and benchmark media outside Git.

## 34. Security and privacy requirements

- Require source authorization, documented consent and an obvious capture indicator. Default to video only, no background capture, recording or external model calls. Stop releases permissions in use. Keep demonstration footage non-sensitive and rights-cleared.
- Bind local services to loopback or private networks. Restrict allowed hosts and origins even locally. Use a local authenticated session via a maintained library, HTTP-only cookies with Secure on HTTPS, CSRF protection and short-lived least-privilege room grants. Before remote use require established OIDC, HTTPS/WSS, WebRTC encryption, authorization on every resource and rate limits. Transport encryption alone does not hide frames from authorized inference participants.
- Store server credentials in environment bindings or a secret store. Encrypt camera credentials at rest. Never include tokens in logs or public Next variables. Use private media roots, opaque identifiers, short-lived signed access and encrypted volumes for sensitive data.
- Disable arbitrary URL ingestion initially. Later allow only approved endpoints and protocols through a restricted connector. Validate DNS results at connection and redirects, block metadata, loopback and unauthorized private ranges for IPv4 and IPv6. Explicitly scope private camera networks. Apply equivalent controls to webhook destinations.
- Stream uploads into a private quarantine, inspect signatures and decoded dimensions in a patched, network-disabled, resource-constrained process. Reject playlists, traversal, malformed media and oversized decode workloads. Limit bytes, time, simultaneous sessions and disk. Never interpolate filenames into shell commands.
- Log principal, action, object ID, time and outcome for grant, export, change and deletion. Exclude tokens, frames and sensitive query content. Before multi-user launch test tenant isolation in SQL, vector retrieval, object access, caches and sockets. Provide immediate revocation and auditable deletion including derived data.

## 35. Performance requirements

All numbers below are **provisional acceptance targets**, with no measured baseline. Reference workload is one 720p30 source on the recorded test machine, warm model, 5 Hz sampling, local network. Report reduced rates honestly on slower hardware.

| Metric | Initial gate |
|---|---|
| Playback | At least 27 displayed FPS for supported 30 FPS fixture, including a 10 s detector stall |
| Throughput | Target 5 completed predictions/s at 5 Hz with 5% scheduling tolerance (≥4.75/s). Explore 10 and 15 Hz |
| Latency | Warm model p95 ≤180 ms, capture-marker to visible overlay p95 ≤500 ms. Report p50 and p95 separately |
| Spatial and temporal alignment | Static synthetic corners within 2 CSS pixels after transforms. File skew p95 ≤250 ms, live p95 ≤500 ms with explicit marker test |
| Bounds | SDK capacity 1, one pending image and one in flight, one waiting prediction per client, event queue ≤100 |
| Stability | One hour without crash or sustained memory growth. Final five-minute median RSS within 10% of minutes 10–15 and inspect trend |
| Recovery | Resume within 10 s of network restoration after a 5 s outage in at least 9 of 10 trials. Zero old-session boxes |
| Quality | IDF1 ≥0.75 on staged baseline, appearance and loss precision and recall each ≥0.85 on labeled fixtures |
| Persistence | Zero duplicate transition keys under replay. Healthy database commits visible in timeline within one second p95 |

## 36. Evaluation and benchmarking strategy

Create a consented corpus with static, busy, short-duration, occlusion, blank, lighting-change and camera-motion scenes. Label boxes, IDs, event boundaries and coverage gaps. Separate tuning and held-out scenes by recording. Aim for at least 30 examples per event type plus negatives before quoting quality. Publish counts and uncertainty, including weaknesses on rare events.

1. Record CPU, RAM, GPU, VRAM, device drivers, OS, clocks, browser, codec, resolution, model hash, runtime, precision, thresholds, locks, dataset checksum and seed. Cloud inspection found four CPU equivalents by quota, 32 GiB memory limit and no nvidia-smi on PATH. This does not describe the user's hardware.
2. Measure first download, cached load and first prediction separately. Warm up 30 frames, then repeat at least three five-minute runs per condition. Use synchronized GPU timings, batch one and the same samples. Compare offline maximum throughput with paced playback separately.
3. Count input, selected, replaced, failed, completed and displayed frames over elapsed wall time. Record decode, queue, conversion, inference, association, persistence and rendering spans. Use a filmed or encoded clock marker for end-to-end latency. Do not substitute inference time for capture delay.
4. Report p50/p95, CPU, GPU utilization, peak VRAM, RSS, queue depth, active sessions and tracks, event rate, storage growth, errors and cost per stream-hour. Record unavailable GPU metrics as unavailable. Avoid IDs as metric labels.
5. Use TorchMetrics mAP at IoU 0.50–0.95, TrackEval HOTA, IDF1 and switches. Match events one-to-one by source, class, type and ground-truth trajectory within ±1 second of semantic boundary. Score confirmation delay separately. Report precision, recall, F1 and missed short events by duration.
6. For search report Recall@1/5/10 and MRR on judged queries, including absent evidence. Audit citation validity, supported claims and abstention. Compare against SQL-only and vector-only baselines. Report raw results, confidence intervals by recording and reproducible commands.

## 37. ML research opportunities

**Can adaptive processing preserve event recall and retrieval quality while reducing resource use?** Compare fixed 30, 15 and 5 Hz with motion, confidence, track stability, pressure-aware and event-triggered policies. Reuse available sampling first. Include periodic exploration so static scenes cannot starve. Hold detector and corpus fixed, then vary model size, runtime, precision, retention and stream count independently.

Measure energy or compute time per source hour, total wall cost, p95 delay and recall together. A proposed win saves at least 20% compute with at most two percentage points of event recall and Recall@5 loss, no latency regression and no hidden short-event collapse. Include decode and idle costs. Reject gains that disappear on held-out footage. Use CVAT, existing Colab Pro and PyTorch only for demonstrated gaps. Consider temporal classifiers, learned sampling or fine-tuning after error analysis. Add MLflow only when manifests cannot track experiments adequately.

## 38. Development phases

```mermaid
flowchart LR
  A[0 Research and review] --> B[1 File proof]
  B --> C[2 Live transport]
  C --> D[3 Functional MVP]
  D --> E[4 Visual memory]
  E --> F[5 Semantic search]
  F --> G[6 Optimization]
  G --> H[7 Platform expansion]
  H --> I[8 Research publication]
  B -.-> I
```

The solid path is the default release order. Preserve Phase 1 benchmarks throughout. After MVP, performance investigations can begin early if a measured failure blocks further work. Do not let later research or optional features delay the working baseline.

## 39. Phase acceptance criteria

| Phase and dependency | Deliverable and review gate |
|---|---|
| 0 • initial checkout | Inspect sources, metadata, hardware and licenses. Record conflicts, decisions, test plan and costs. Review this PRD before implementation |
| 1 • approved 0 | Load public Nano, process a local labeled clip and track across frames. Compare isolated server and native CPU, record unavailable paths and GPU if present. Validate color, boxes, IDs, cold/warm timings, license and cached offline run. Select one backend against §35 |
| 2 • working 1 | Publish webcam, subscribe in Python, render metadata and verify §35 geometry, latency, stall, queue and reconnect gates. Confirm permission denial and stop cleanup |
| 3 • working 2 | Demonstrate F1–F6 for both sources, persisted timeline after restart, configurable settings, event quality, one-hour soak and fresh-machine setup. Pass §35 or obtain explicit target revision |
| 4 • accepted 3 | Save selected frames and clips, embed and query with pgvector. Inspect 20 event associations and verify zero accessible derivatives after expiry, quota and crash recovery tests |
| 5 • indexed 4 | Evaluate at least 50 judged queries, target Recall@5 ≥0.80, all citations resolve within scope and ≥95% of reviewed factual claims supported. Test abstention on missing evidence |
| 6 • measured 5 | Compare fixed and adaptive policies, CPU and available GPU, ONNX parity, quantization and two streams. Adopt only gains meeting §37 or retain baseline with negative findings |
| 7 • stable 6 | Prove authorized RTSP and RTMP, one additional model, versioned pipeline and deduplicated webhook under retries. Test monitoring, isolation, spend caps and deployment recovery before public access |
| 8 • 7 and baseline corpus | Document failure cohort, reproduce baseline and one intervention on held-out data. Publish benchmark, limitations and engineering case study with licensed artifacts. Training optional |

## 40. Testing strategy

| Level | Critical checks |
|---|---|
| Unit | Synthetic RGB/BGR, padding reversal, rotation, time discontinuities, invalid boxes, confidence thresholds, blank versus failed samples, state transitions and duplicate suppression |
| Contract | Golden detection and event JSON across Pydantic and TypeScript, unknown versions, invalid IDs, stale order and malformed inputs |
| Integration | Real model smoke fixture, SDK subscribe and teardown, file range access, migration from empty database, transactions, replay and expiry |
| Browser | Playwright fake camera and file, permission denial, resize, mirrored preview, stop, reconnect, seek and timeline reload. Confirm real device manually |
| Fault and security | Slow model, dead child, blocked socket, disk full, database restart, hostile upload, denied origin, expired grant and cross-owner access |
| Release | Clean locked install, offline cached replay, CPU performance report, optional GPU profile, one-hour soak and restore drill |

Use strict TypeScript and typed Python boundaries. Run lint, type checks, pytest, production build and focused browser tests in GitHub Actions as each component lands. Keep tests deterministic with fixture clocks. Report failed, skipped and hardware-dependent checks separately. Keep models and private footage out of public CI artifacts.

## 41. Infrastructure cost estimates

USD planning model as of 14 December 2026. Excludes engineering time, existing hardware, Internet subscription and existing Colab Pro. No resources purchased. Provider documentation is a snapshot. Confirm account eligibility, region, taxes and current rates before use.

| Item | Cost model and constraints |
|---|---|
| Local development | $0 mandatory recurring infrastructure. Incremental power = watts / 1000 × hours × local kWh rate. Example 100 W × 40 h at $0.20/kWh costs $0.80 |
| Optional GPU | Illustrative $0.50/hour × 10 hours = $5, not a quote. Include idle, storage and startup. At two real-time streams and 80% utilization, $0.50 / (2 × 0.8) ≈ $0.31 per processed stream-hour |
| Continuous video | Decimal GB = Mbps × 0.45 × hours. At 2 Mbps, 0.9 GB/hour or 648 GB per 30 days. Disabled by default |
| Event-only | 60 events/hour × 2 KB × 720 hours ≈86 MB metadata before indexes. At 150 KB/frame add 6.48 GB/month. Eight-second clips at 2 Mbps add 86.4 GB/month before deduplication |
| Object storage | R2 Standard docs list 10 GB-month, 1M Class A and 10M Class B operations free monthly, then $4.50/M writes-class and $0.36/M reads-class with rounding. Direct egress free. Transition notice lists $0.015/GB-month moving to $0.0185 for new subscriptions Jan 1 2027 and existing March 15. Budget higher rate pending confirmation |
| Database | Local PostgreSQL $0. Neon docs list Free 100 CU-hours, 1 GB per project with 20 GB aggregate cap and 5 GB egress per project monthly. Launch example 50 CU-hours × $0.106 plus 1 GB × $0.35 = $5.65 before extras. Check extension and idle behavior |
| Media, frontend and API | Local $0. For public demo allocate at most $12/month to a shared small host for UI, API and optional single-node media, subject to capacity and bandwidth quote. Static recorded demo can omit live services |
| Network | At 2 Mbps, ten viewer-hours consume about 9 GB outbound plus overhead. Include TURN and worker traffic separately. Multiply billable GB by host rate. R2 terms do not cover SFU traffic |
| Model APIs | Default $0. For optional hosted inference multiply sampled images by model rate. At 5 Hz one hour means 18,000 images. Include tokens or billed seconds separately |

Cap extra development spend at $30 total, default $0. Demo envelope $0–20/month, for example $12 shared hosting, $0 eligible database and storage, $5 transfer allowance and $3 contingency. If free tiers are unavailable, recompute before enabling. Use hard session durations, quotas and shutdown timers. A continuously rented GPU at the example rate alone costs $360 per 30 days. Price live services only after checking provider terms. Public hosting and GPU quotes were inaccessible.

## 42. Software and model licensing considerations

| Component | Finding and release action |
|---|---|
| FrameFlux | No project license observed. Recommend Apache-2.0 subject to owner approval and dependency review before public distribution |
| Roboflow | Inference README distinguishes Apache-2.0 core, separately licensed models and source-available enterprise functionality. Avoid enterprise features. Check image contents and cloud terms independently |
| RF-DETR | Upstream lists package and Nano detection weights under Apache-2.0. Plus variants including XL and 2XL use Platform Model License terms. Exclude plus and verify exact checkpoint and notices |
| Tracking and runtime | Trackers Apache-2.0, Supervision MIT, LiveKit server and SDK metadata Apache-2.0, FastAPI and ONNX Runtime MIT, MediaMTX MIT, pgvector PostgreSQL license. Review transitive binaries and notices |
| Media | FFmpeg generally LGPL 2.1+ with GPL components changing obligations and nonfree combinations restricting redistribution. Inspect actual FFmpeg and OpenCV wheel build flags, codecs, notices and patent exposure for target jurisdiction |
| Later ML | Verify exact SigLIP, CLIP, Qwen-VL, tokenizer, training data and derivative rights separately. No family-wide clearance. Check CUDA, TensorRT, Docker Desktop and managed-service terms before distribution |

Maintain a software bill of materials, artifact URLs and hashes, license copies, attribution and model cards. Check dataset rights for footage, labels, evaluation and publication independently. No default AGPL model substitution without review. This is engineering screening, not legal clearance.

## 43. Architectural decisions

Proposed records. Each row identifies the problem, alternatives, initial benefit, limitation and evidence that would reopen it.

| ID and question | Recommendation and benefit | Trade-off, validation and revisit condition |
|---|---|---|
| 01 Detector backend | Compare preferred Inference with native Nano. Favor native on parity for simpler dependencies | More pipeline ownership. Switch on §19 performance or verified workflow savings |
| 02 Execution boundary | In-process within vision child over HTTP server to avoid copies | Native crash ends session. Measure restart and HTTP overhead. Separate if incompatible or shared GPU needed |
| 03 Browser transport | LiveKit over JPEG socket uploads or custom WebRTC for congestion handling and playback | ICE and server cost. Test NAT and stall. Simplify if scoped permanently to local files |
| 04 Metadata | API WebSocket over LiveKit data packets for common file and live delivery | Independent clocks and TCP backlog. Measure age under loss. Consider lossy room data for transient overlays only |
| 05 Search storage | PostgreSQL then pgvector over independent vector service for scoped joins | Shared CPU and index limits. Revisit if measured recall or p95 fails after tuning |
| 06 Development | Host app plus Compose dependencies over all-container setup for debugging | OS variance. Validate clean installs and ICE. Containerize more on reproducibility failures |
| 07 Association | Standalone Trackers for plain detections, workflow tracker if equivalent | Extra state and tuning. Compare IDF1, reset and sequence behavior. Never run both in production |
| 08 Evidence | Local private files over object storage for zero service cost | Single-machine durability. Test restore and quota. Switch on shared or ephemeral hosts |
| 09 Sampling | Fixed rate over adaptive for interpretable baseline | May miss brief events. Change only on §37 results |
| 10 Ownership | One backend plus child over distributed workers for simple lifecycle | One active source. Revisit after multi-stream saturation or high availability requirement |
| 11 Device | CPU first over mandatory GPU for accessibility | Lower throughput. Benchmark same weights and quality. Add GPU profile if CPU misses targets and cost fits |

## 44. Risks and mitigation

| Risk and warning | Mitigation and owner |
|---|---|
| Dependency drift, import failure | ML maintainer isolates locks, restores last validated artifact and reruns fixtures |
| Silent device fallback or memory growth | Runtime maintainer logs provider and memory, runs soak, enforces bounds and pauses analysis |
| Overlay drift or swapped channels | Media maintainer tests clock markers and color bars, suppresses misleading boxes |
| Occlusion, domain shift or ID churn | CV maintainer audits misses by cohort, adjusts confirmation and reports uncertainty |
| Lost history or retained private media | Backend maintainer tests replay, access revocation, orphan cleanup and recovery |
| Unreachable media or unauthorized grants | Platform maintainer verifies ICE, expiry, origin checks and least privilege before remote access |
| Unsupported answers or leaked evidence | Retrieval maintainer tests scope, citation entailment and abstention before enabling chat |
| Spend or licensing surprise | Project owner audits cost per hour, quota alerts, terms and artifact provenance before release |

## 45. Open questions

**Review gate.** Is the one-source local workflow with optional screen sharing and native Nano as the tie-breaker acceptable? Confirm reference hardware and a rights-cleared staged clip before treating performance as representative.

**Phase 1 experiments.** Which backend works from cached weights without a key or external traffic? Does CPU meet the latency and ID gates? Which OS and accelerator deserve maintained profiles? Record evidence before pinning.

**Before public use.** Choose project license, identity provider, approved retention and deletion windows, data jurisdiction, hosting budget and permitted camera networks. Decide whether remote viewing or a recorded public demonstration is actually necessary. These do not block local design review.

## 46. Definition of done

- Phase 0 produces this reviewable reference, including disclosed gaps. No Phase 1 work until review.
- Each implementation milestone requires its §39 gate, repeatable commands, locked artifacts, applicable tests, measurements, documented errors and updated decisions. Keep the previous working workflow intact.
- MVP completion requires a second clean setup to reproduce both journeys, original playback during detector failure, observable queue limits, verified event persistence, meaningful latency and quality reports, security checks and an honest list of unsupported configurations. Missing optional hardware is documented separately.
- Before release, review privacy, licenses, cost controls, restore procedures and incident handling. Update this document when scope, evidence or decisions change.

## 47. Official references and evidence limits

Research conducted 14 December 2026. The following sources were inspected through upstream repository files, release records and package registries. Moving branches and latest endpoints can change. Capture immutable revisions during Phase 1.

- [Inference](https://raw.githubusercontent.com/roboflow/inference/HEAD/README.md) · [release](https://api.github.com/repos/roboflow/inference/releases/latest) · [CPU metadata](https://pypi.org/pypi/inference/json) · [GPU metadata](https://pypi.org/pypi/inference-gpu/json) · [RF-DETR access](https://raw.githubusercontent.com/roboflow/inference/main/inference_models/docs/models/rfdetr-object-detection.md) · [ByteTrack block](https://raw.githubusercontent.com/roboflow/inference/main/workflows/roboflow_workflows/core_steps/transformations/byte_tracker/v1.py) · [legacy rate control](https://raw.githubusercontent.com/roboflow/inference/main/inference/core/interfaces/legacy_stream/inference_pipeline.py)
- [RF-DETR](https://raw.githubusercontent.com/roboflow/rf-detr/HEAD/README.md) · [release](https://api.github.com/repos/roboflow/rf-detr/releases/latest) · [package](https://pypi.org/pypi/rfdetr/json) · [Supervision](https://raw.githubusercontent.com/roboflow/supervision/HEAD/README.md) · [release](https://api.github.com/repos/roboflow/supervision/releases/latest) · [package](https://pypi.org/pypi/supervision/json) · [Trackers](https://raw.githubusercontent.com/roboflow/trackers/HEAD/README.md) · [release](https://api.github.com/repos/roboflow/trackers/releases/latest) · [package](https://pypi.org/pypi/trackers/json)
- [LiveKit](https://raw.githubusercontent.com/livekit/livekit/HEAD/README.md) · [release](https://api.github.com/repos/livekit/livekit/releases/latest) · [network configuration](https://raw.githubusercontent.com/livekit/livekit/master/config-sample.yaml) · [JS client](https://raw.githubusercontent.com/livekit/client-sdk-js/main/README.md) · [React peers](https://registry.npmjs.org/@livekit/components-react/latest) · [JS metadata](https://registry.npmjs.org/livekit-client/latest) · [Python metadata](https://pypi.org/pypi/livekit/json) · [VideoStream](https://raw.githubusercontent.com/livekit/python-sdks/HEAD/livekit-rtc/livekit/rtc/video_stream.py) · [VideoFrame](https://raw.githubusercontent.com/livekit/python-sdks/HEAD/livekit-rtc/livekit/rtc/video_frame.py) · [RingQueue](https://raw.githubusercontent.com/livekit/python-sdks/HEAD/livekit-rtc/livekit/rtc/_utils.py)
- [MediaMTX](https://raw.githubusercontent.com/bluenviron/mediamtx/HEAD/README.md) · [release](https://api.github.com/repos/bluenviron/mediamtx/releases/latest) · [license](https://raw.githubusercontent.com/bluenviron/mediamtx/main/LICENSE) · [FFmpeg licensing](https://raw.githubusercontent.com/FFmpeg/FFmpeg/master/LICENSE.md) · [OpenCV wheel guidance](https://pypi.org/pypi/opencv-python-headless/json) · [pgvector](https://raw.githubusercontent.com/pgvector/pgvector/HEAD/README.md) · [license](https://raw.githubusercontent.com/pgvector/pgvector/master/LICENSE)
- [FastAPI](https://pypi.org/pypi/fastapi/json) · [ORT CPU](https://pypi.org/pypi/onnxruntime/json) · [ORT GPU](https://pypi.org/pypi/onnxruntime-gpu/json) · [CUDA matrix](https://raw.githubusercontent.com/microsoft/onnxruntime/gh-pages/docs/execution-providers/CUDA-ExecutionProvider.md) · [Torch](https://pypi.org/pypi/torch/json) · [release compatibility](https://raw.githubusercontent.com/pytorch/pytorch/main/RELEASE.md) · [Docker WSL2 GPU](https://raw.githubusercontent.com/docker/docs/main/content/manuals/desktop/features/gpu.md)
- [R2 prices](https://raw.githubusercontent.com/cloudflare/cloudflare-docs/production/src/content/docs/r2/pricing.mdx) · [Neon plans](https://raw.githubusercontent.com/neondatabase/website/main/content/docs/introduction/plans.md)

Several hosted documentation and pricing domains returned proxy failures. Repository sources supplied much of the evidence instead. Recheck [Next installation](https://nextjs.org/docs/app/getting-started/installation), [FastAPI sockets](https://fastapi.tiangolo.com/advanced/websockets/), [LiveKit deployment](https://docs.livekit.io/transport/self-hosting/ports-firewall/), [Inference Server](https://docs.roboflow.com/deployment/self-hosted/inference-server), [offline weights](https://docs.roboflow.com/reference/inference/inference-python/offline-weights), [PyTorch wheel selection](https://pytorch.org/get-started/locally/), [SigLIP](https://huggingface.co/google/siglip-base-patch16-224), [Qwen-VL](https://huggingface.co/Qwen/Qwen2.5-VL-7B-Instruct), [LiveKit pricing](https://livekit.io/pricing), [GPU rates](https://www.runpod.io/pricing) and [hosting rates](https://www.digitalocean.com/pricing/droplets) before relying on those paths. Exact container tags, complete dependency resolution, hardware behavior, browser alignment, weight downloads, offline use and all performance targets remain unverified. No application stack was installed or benchmarked for this review.
