# Milestone B.2 — RTSP Decoder, Source Abstraction, and Lifecycle

Status: PASSED (`B.2` isolated run on `work/warehouse-b2`; `OP.2` remains open for `B.3`–`B.4` dataset/archive work)
Base Commit: `2b453ca64b1c1bf004f244ad31cc096401257320` (`origin/dev`)
Environment:
- **Host:** Windows (`win32`), Docker `29.10.1` / Compose `v5.8.1`, Python `3.12.16` (`.venv`, `av==19.1.0`, `pytest==9.2.0`, `ruff`)
- **MediaMTX Service:** `bluenviron/mediamtx:v1.22.1@sha256:6f34ff2cb70de9822abf090b51e9a99cebf90f763b764e2364931df9cc27219a` (Compose project `frameflux-b2`, profile `rtsp`, `127.0.0.1:8554->8554/tcp`)
- **Publisher Fixture:** `.models/warehouse/timestamp_marker.mp4` (`sha256=a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c`, `h264`, `640x360`, `24.0` FPS, labeled `synthetic-replay-loop` / `synthetic_replay`)

## 1. Architecture & Contracts Implemented

- **B.1 Publisher Harness Fix (`scripts/publish_rtsp_fixture.py`):**
  - Replaced shell-joined FFmpeg command in the Docker branch with a static setup script (`apk add --no-cache -q ffmpeg >/dev/null && exec "$@"`) and positional discrete arguments (`_`, `*ff_args`), preserving paths with spaces and read-only fixture mount (`:ro`).
  - Replaced naive `.replace(...)` with `urlparse`/`urlunparse` host-only rewriting (`rewrite_rtsp_url_for_docker`) for `127.0.0.1`/`localhost` -> `host.docker.internal`, preserving userinfo, port, path, and query.
  - Added `redact_secrets` / `run_publisher_command` so credentials are redacted in both helper output and surfaced failure stderr.
- **Shared Media Contracts (`backend/app/media/contracts.py`):**
  - Defined `ClockQuality` (`declared_file_origin`, `synchronized_camera`, `receiver_estimate`, `synthetic_replay`, `unknown`), `FramePacket` (`source_id`, `epoch_id`, `seq`, `source_pts_us`, `capture_at`, `clock_quality`, `frame_rgb`, `width`, `height`, `rotation`, `received_monotonic`, `time_base`, `pts_missing`, `origin_pts_us`), `StreamProbeResult`, and `FrameSource` (`open`/`read`/`close` + explicit `SourceEndOfStream`, `SourceTransientError`, `SourceInvalidFrameError`, `SourceCancelledError`, `SourceAdmissionError`).
  - Added `FramePacket.to_frame_input(session_id)` and `SessionManager.submit_packet(...)` (`backend/app/streams/worker.py`) + `"reset_session"` in `VisionProcess` (`backend/app/streams/process.py`) so a new epoch resets `last_source_us`, `frame_seq`, and downstream `VisionEngine` tracking state.
- **RTSP Decoder, Admission, Probe, and Lifecycle (`backend/app/streams/rtsp.py`, `backend/app/api/sources.py`, `backend/app/api/health.py`, `backend/app/main.py`):**
  - `RtspFrameSource`: PyAV TCP RTSP reader (`rtsp_transport=tcp`, `stimeout`, `timeout=(connect, read)`), exact `Fraction` PTS conversion relative to epoch origin, missing-PTS `TimeBase.ARRIVAL` fallback, discontinuity detection -> new `epoch_id`, single RGB24 conversion, single rotation, and dimension validation.
  - `RtspDecoderProcess` & `probe_rtsp_stream`: isolated `spawn` child processes so stuck native FFmpeg calls can be terminated on cancellation or timeout without blocking the FastAPI event loop.
  - `RtspAdmissionPolicy` & `validate_rtsp_target`: validates `rtsp://` scheme, allowed ports (`554`, `8554`), metadata host blocklist, DNS resolution, approved subnets/hosts, and narrow loopback fixture exception (`127.0.0.1`/`localhost`/`::1` on port `8554`).
  - `RtspSourceRunner` & `RtspSourceManager`: single owner per `source_id` (`409` on duplicate start, idempotent `stop`), 1-slot bounded `latest_packet` handoff counting `dropped_frames`, `idle`/`connecting`/`running`/`reconnecting`/`offline`/`stopped` states (`SourceLifecycleState.OFFLINE` added in `vision/contracts/schemas.py`), jittered exponential backoff (`1, 2, 4, 8, 16, 30` s cap) with stable-reception reset, startup reconciliation and shutdown cleanup in `backend/app/main.py`, and Prometheus counters in `/api/v1/metrics/prometheus`.
  - Admin route `POST /api/v1/sources/{source_id}/connection-test` (plus `/rtsp/start`, `/rtsp/stop`, `/rtsp/status`) returning sanitized codec, dimensions, FPS, clock quality, latency, and error.

## 2. Live MediaMTX 6-Step Integration Timeline

Executed against `frameflux-b2-mediamtx-1` (`127.0.0.1:8554/warehouse-test`) with `scripts/publish_rtsp_fixture.py --docker --loop`:

| Step | UTC Timestamp | Observation / Metrics |
|---|---|---|
| 1. Publisher Ready | `2026-12-17T20:48:25.502Z` | `h264`, `640x360`, `24.0` FPS, `clock_quality=synthetic_replay` |
| 2a. Admin Probe | `POST /api/v1/sources/{id}/connection-test` | `ok=true`, `codec=h264`, `640x360`, `fps=24.0`, `clock_quality=synthetic_replay`, `latency_ms=4000.0`, no credentials leaked |
| 2b–3. Epoch 1 & Bounded Handoff | `2026-12-17T20:48:48.033Z` – `20:48:50.781Z` | Epoch `a02c4ccd-1c1f-4358-bfbe-76c486b21e0f`, `seq=1..5`, `source_pts_us=[0, 41666, 83333, 125000, 166666]` (`origin_pts_us=2314567`); slow consumer: `received=32`, `decoded=32`, `dropped=30`, `queue_depth=1`, `session_completed_frames=2` |
| 4. Publisher Stopped | `2026-12-17T20:48:50.842Z` | State transitioned `running` -> `reconnecting` (`last_error="RTSP stream ended"`, `last_good_frame_at=2026-12-17T20:48:50.780976+00:00`, `reconnect_count=1`) |
| 5. Publisher Restart & Same-Lifecycle Reconnect | Publisher ready `20:49:52.821Z`, recovered `20:50:07.024Z` | Same `RtspSourceRunner` reconnected automatically in **14.203s** from publisher readiness (**76.172s** total interruption including Docker `alpine:3.20` `apk add ffmpeg` startup); new epoch `bb3fa996-cd78-44a6-93ba-f06953b9fa9b`, `seq` reset `1..5`, `source_pts_us=[0, 41667, 83334, 125000, 166667]` (`origin_pts_us=2334544`), `state=running` |
| 6. Stop & Repeatability | `2026-12-17T20:50:07.844Z` – `20:50:22.417Z` | Child exited cleanly, `state=stopped`, 0 retries fired during 1.5s post-stop wait, second start/stop cycle reached `running` and `stopped` cleanly |

## 3. Verification Commands & Results

- `.\.venv\Scripts\python.exe -m pytest -q`: **52 passed**, 0 failed (exit code `0`) — includes `backend/tests/test_rtsp_source.py` (8 tests), `backend/tests/test_publish_rtsp_fixture.py` (3 tests), `backend/tests/test_native_media.py` (4 tests), `backend/tests/test_api.py` (4 tests), and all existing backend/vision suites.
- `.\.venv\Scripts\ruff.exe check backend scripts/publish_rtsp_fixture.py vision/contracts/schemas.py`: **0 errors** (exit code `0`; full-repo `ruff check .` reports 3 pre-existing issues in untouched legacy `vision.py` / `test_vision.py`).
- `docker compose --profile rtsp config --quiet`: exit code `0`.
- `docker compose --profile media config --quiet`: exit code `0`.
- `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py`: exit code `0` (`sources_count=6`, `fixtures_count=4`, `queries_count=10`, `tracker_records=84`).

## 4. Limitations & Open Scope

- **Authorization (pending J.1):** `POST /api/v1/sources/{id}/connection-test` and `/rtsp/{start,stop,status}` operate within the local development boundary; full RBAC/admin authentication is deferred to `J.1`.
- **Unverified Environments:** Physical IP camera hardware (`K.2`) and a live LiveKit SFU server (`tests/e2e/livekit.spec.ts`) were not exercised in this run.
- **OP.2 Provenance:** `B.1`/`B.2` fixture provenance and MediaMTX recovery evidence are recorded here; `OP.2` remains open for `B.3` (archive segment recorder), `B.4` (time mapping/playback), and `B.5` (durable index jobs).
