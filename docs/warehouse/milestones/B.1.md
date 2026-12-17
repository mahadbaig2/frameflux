# Milestone B.1 — Simulated RTSP Source (`B.1` + `OP.2` Fixture Provenance)

Status: PASSED (`S0` closed for development baseline; `B.2` next)
Commit / branch: `dev` at `6a0dc1ffdc84a41e0027730b0f44e572f9a2e7e2` (before B.1 commit)
Prerequisites and actual environment:
- **Host:** Windows, Docker `29.10.1` / Compose `v5.8.1`, Python `3.12.16` (`$env:TEMP\frameflux-a2-venv`, `av==19.1.0`).
- **MediaMTX Image:** `bluenviron/mediamtx:v1.22.1@sha256:6f34ff2cb70de9822abf090b51e9a99cebf90f763b764e2364931df9cc27219a` (`v1.22.1`).
- **Publisher FFmpeg / ffprobe:** `alpine:3.20` (`ffmpeg 6.1.1` / `ffprobe 6.1.1`).

## MediaMTX Service & Configuration

- **Compose Profile:** `rtsp` in `docker-compose.yml` (compatible with existing `postgres` and `media` LiveKit profiles).
- **Host Binding & Port:** `127.0.0.1:${MEDIAMTX_RTSP_PORT:-8554}:8554` (TCP RTSP only; RTMP/HLS/WebRTC/SRT disabled).
- **Config File:** `infrastructure/mediamtx/mediamtx.yml` — single path `warehouse-test` (`source: publisher`) with internal scoped credentials (`ff_pub` for `publish`, `ff_read` for `read`; credentials redacted in all script/test output).
- **Start / Stop Commands:**
  - Start: `docker compose --profile rtsp up -d mediamtx`
  - Stop: `docker compose --profile rtsp down`

## Published Fixture Provenance (`OP.2`)

- **Fixture:** `.models/warehouse/timestamp_marker.mp4` (synthetic timestamp + color marker fixture from `scripts/generate_timestamp_marker.py --docker`).
- **SHA-256:** `a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c`
- **Publish Command (synthetic replay loop, H.264 stream copy):**
  `python scripts/publish_rtsp_fixture.py --docker --loop --expected-sha256 a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c`
- **Negotiated Stream (`ffprobe` + `PyAV`):** `h264`, `640x360`, `24/1` FPS (`24.0`). Looping is explicitly labeled `synthetic-replay-loop` and never treated as original live capture.

## Three-Stage Interruption & Recovery Trace

MediaMTX container `frameflux-mediamtx-1` (`29ad815690afc328af4b566cfce3e71c9a3074262ed7cfc4db749d14d32fce04`) started once at `2026-12-17T20:10:02.970223232Z` and remained running across all three stages:

1. **Stage 1 — Live Probe & Decode (`2026-12-17T20:10:36.482706+00:00`):**
   - `PyAV` opened `rtsp://***:***@127.0.0.1:8554/warehouse-test` (`rtsp_transport=tcp`, `stimeout=3000000`) and decoded `5` frames: `[(0, 640, 360, 5.0833), (1, 640, 360, 5.125), (2, 640, 360, 5.1667), (3, 640, 360, 5.2083), (4, 640, 360, 5.25)]`.
   - `ffprobe` reported `codec_name=h264`, `width=640`, `height=360`, `r_frame_rate=24/1`.
2. **Stage 2 — Publisher Disconnect (`2026-12-17T20:11:09.742457+00:00`):**
   - Stopped the publisher container while keeping `frameflux-mediamtx-1` up (`StartedAt` unchanged).
   - `PyAV` failed in `0.016s` with `HTTPNotFoundError [Errno 875574520] Server returned 404 Not Found: 'rtsp://***:***@127.0.0.1:8554/warehouse-test'`.
3. **Stage 3 — Publisher Restart & Fresh Reader Reconnect (`2026-12-17T20:11:50.581568+00:00`):**
   - Restarted `scripts/publish_rtsp_fixture.py --docker --loop` to `warehouse-test`.
   - Opening a **fresh** `PyAV` reader succeeded in `26.297s` (including `alpine:3.20` `apk add ffmpeg` container startup), decoding `5` frames (`h264 640x360`, `pts 5.0833..5.25s`). Note: this validates fresh reader reconnect to the same un-restarted MediaMTX path; automatic in-process reader backoff/reconnect belongs to **B.2**.

## Validation & Remaining `OP.2` / `B.2` Scope

- `docker compose --profile rtsp config --quiet` (`0`) and `docker compose --profile media config --quiet` (`0`).
- `scripts/validate_warehouse_registry.py` (`0`), `ruff check` (`0`), `pytest -q` (`41 passed`, `0`).
- **Remaining `OP.2` work:** Full DVC pipeline stages (`acquire_public`, `normalize`, `validate`, `split`), FiftyOne dataset roundtrip, and CVAT annotation roundtrip remain due in `B.3–B.4`.
- **Next milestone:** **B.2 — Source abstraction, credentials, and RTSP lifecycle** (`backend/app/streams/rtsp.py`, `FrameSource`, exponential reconnect backoff, and credential redaction).
