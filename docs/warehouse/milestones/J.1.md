# Milestone J.1 — Authentication, RBAC, and Camera-Scoped Access

Status: **Implemented & Verified in Isolated Test Suite (`OP.9` and `J.2–J.4` remain pending before `S9` / LAN exposure)**  
Starting `origin/dev` SHA: `191c5b94ce25842232ffefbbe180bd8100aeaac5` (after `OP.4` merged to `dev`)  
Work branch: `work/warehouse-j1`  
New Alembic Head: `j1a2b3c4d5e6` (additive on `e5f6a7b8c9d0`)  
Evaluation Date: `2026-12-23`

> **LAN Readiness Notice:** `J.1` is a prerequisite for LAN access, and the broader secure operations gate (`S9`) remains subject to `J.2–J.4` (TLS reverse proxy, offline Compose hardening, retention/backup, and CI/metrics gates) as well as `OP.9`.

---

## 1. Architecture & Libraries

- **Password Hashing (`backend/app/auth/security.py`):** Argon2id via `argon2-cffi==25.1.0` (`argon2.PasswordHasher`), minimum password length `12` characters.
- **Session Mechanism (`backend/app/database/models.py`, `backend/app/api/auth.py`):**
  - High-entropy opaque server-side tokens (`secrets.token_urlsafe(32)`) stored only as `SHA-256` hex digests in `auth_sessions.token_hash`.
  - Delivered via `HttpOnly`, `SameSite=Lax` cookie (`ff_session`, `Secure` controlled by `FRAMEFLUX_COOKIE_SECURE`) and `Authorization: Bearer <token>` for API/CLI clients.
  - **CSRF Protection:** Cookie-authenticated state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`) require `X-CSRF-Token` matching the session's `csrf_token` in constant time (`hmac.compare_digest`).
  - **Expiry & Revocation:** Configurable TTL (`FRAMEFLUX_SESSION_TTL_SECONDS`, default `28800`s / 8h). Explicit logout (`POST /api/v1/auth/logout`), admin session revocation (`POST /api/v1/auth/users/{user_id}/revoke-sessions`), user deactivation (`is_active=false`), and password rotation immediately revoke active sessions.
  - **Rate Limiting & Audit:** Sliding-window login failure limiter (`FRAMEFLUX_LOGIN_RATE_LIMIT_ATTEMPTS=5`, `FRAMEFLUX_LOGIN_RATE_LIMIT_WINDOW_S=60` -> `429`). Security events (`auth.bootstrap_admin`, `auth.login`, `auth.logout`, `auth.csrf_denied`, `rbac.denied`, `source.access`, `user.*`, `camera_permission.*`, `session.revoke_all`) recorded in `audit_logs` without credentials or footage.
- **One-Time Admin Bootstrap (`backend/app/auth/bootstrap.py`):**
  - `POST /api/v1/auth/bootstrap` (gated by `FRAMEFLUX_BOOTSTRAP_SECRET` via `X-Bootstrap-Secret`) or `python -m backend.app.auth.bootstrap`.
  - No default password; refuses (`409` / `BootstrapConflictError`) once any `admin` account exists.
- **WebSocket Active Re-Authorization (`backend/app/api/sessions.py`, `backend/app/core/config.py`):**
  - `WS /api/v1/sessions/{session_id}/live` validates `Origin` (`4403`), then **authenticates the principal before looking up `session_manager.get(session_id)`** (`4401` for unauthenticated callers even on nonexistent session IDs, preventing session existence probing), then checks `require_source_access` (`4403`) before `accept()`.
  - During an active subscription, the receive loop re-validates session state (not expired, not revoked, `user.is_active`) and live `camera_permissions` at least every `FRAMEFLUX_WS_REAUTH_INTERVAL_S` (default `5.0`s). Revoked camera grants close the subscriber with `4403`; expired/revoked sessions close with `4401`.
  - Disconnecting or revoking one subscriber removes only that socket from `managed.subscribers`, preserving other authorized viewers.
- **Minimal Frontend Auth Compatibility (`components/auth/AuthGate.tsx`, `app/layout.tsx`, `lib/api.ts`, `lib/livekit.ts`, `components/layout/AppShell.tsx`, `app/page.tsx`, `app/monitor/page.tsx`, `app/warehouse/page.tsx`):**
  - Added `authFetch()` with `credentials: "include"`, automatic `X-CSRF-Token` from `ff_csrf` on `POST`/`PUT`/`PATCH`/`DELETE`, and an `authEpoch` guard so stale pre-login `401` responses cannot clear a newly established session.
  - Added `AuthGate` in `app/layout.tsx` (wrapping `{children}` so page `useEffect`s and `<header>` titles do not mount or fire unauthenticated `/metrics`/`/sources`/`/models` requests behind the Sign-In gate), Sign-Out in `AppShell`, and a non-admin `403` guard on `api.getMetrics()` in `app/page.tsx`.

---

## 2. Role & Permission Matrix (`admin`, `operator`, `investigator`)

| Capability / Endpoint Group | Anonymous | `investigator` | `operator` | `admin` | Camera Scope Enforcement |
|---|---|---|---|---|---|
| `GET /api/v1/health/live`, `/health/ready` | Allow | Allow | Allow | Allow | Public liveness/readiness (no PII/secrets) |
| `POST /api/v1/auth/bootstrap` | Secret-gated (once) | — | — | — | Disabled (`409`) once admin exists |
| `POST /api/v1/auth/login` | Allow (rate-limited) | Allow | Allow | Allow | Issues session + live `permitted_source_ids` |
| `POST /api/v1/auth/logout`, `GET /auth/me` | Deny (`401`) | Allow | Allow | Allow | Self session only |
| `POST/GET/PATCH /auth/users*`, `permissions*`, `audit-logs` | Deny (`401`) | Deny (`403`) | Deny (`403`) | Allow | Admin-only (`GET /users/{id}/permissions` allows self) |
| `GET /api/v1/metrics`, `/metrics/prometheus` | Deny (`401`) | Deny (`403`) | Deny (`403`) | Allow | Admin-only observability |
| `GET /api/v1/sources`, `GET /sources/{id}` | Deny (`401`) | Permitted | Permitted | All | List filtered; `403` on unpermitted `source_id` |
| `POST/PATCH/DELETE /sources*`, `connection-test`, `rtsp/start|stop`, `zones` write | Deny (`401`) | Deny (`403`) | Deny (`403`) | Allow | Admin-only source/RTSP/zone management |
| `GET /sources/{id}/zones*`, `rtsp/status` | Deny (`401`) | Permitted | Permitted | All | `require_source_access(source_id)` |
| `GET /sources/{id}/coverage`, `recordings`, `playback/resolve`, `recording/status` | Deny (`401`) | Permitted | Permitted | All | `require_source_access(source_id)` |
| `POST /sources/{id}/recording/start|stop`, `POST /recordings/{id}/index`, `POST /index-jobs/{id}/cancel` | Deny (`401`) | Deny (`403`) | Deny (`403`) | Allow | Admin-only archive/index lifecycle |
| `GET /recordings/{id}/playback` (incl. `Range`), `frame`, `observations` | Deny (`401`) | Permitted | Permitted | All | Resolves `Recording.source_id` -> `require_source_access` |
| `GET /observations/{id}/crop` | Deny (`401`) | Permitted | Permitted | All | Resolves `VisualObservation.source_id` -> `require_source_access` |
| `GET /index-jobs/{id}` | Deny (`401`) | Permitted | Permitted | All | Resolves `IndexJob.source_id` -> `require_source_access` |
| `POST/DELETE /sources/{id}/sessions*`, `grant`, `media`, `frame` | Deny (`401`) | Deny (`403`) | Permitted | All | Operator/Admin + `require_source_access(source_id)` |
| `GET /sessions/{id}`, `WS /sessions/{id}/live` | Deny (`401`/`4401`) | Permitted | Permitted | All | WS authenticated before `accept()`; `4403` on denial |
| `POST /uploads`, `GET /uploads/{id}` | Deny (`401`) | `GET` linked only | Allow | All | `UploadAsset.uploaded_by` or linked permitted session |
| `GET /events*`, `GET /evidence*`, `GET /evidence/{id}/file` | Deny (`401`) | Permitted | Permitted | All | Query filtered / `TemporalEvent.stream_id` checked |
| `DELETE /events*`, `DELETE /evidence/{id}`, `POST /evidence/sweep|reconcile` | Deny (`401`) | Deny (`403`) | Deny (`403`) | Allow | Admin-only retention/deletion |
| `POST /search`, `POST /assistant` (legacy) | Deny (`401`) | Permitted | Permitted | All | Filtered to `permitted_source_ids`; ref evidence checked |
| `POST /warehouse/scans` | Deny (`401`) | Deny (`403`) | Permitted | All | Checks `entry.stream_id` for every CSV row |
| `POST /warehouse/movements` | Deny (`401`) | Permitted | Permitted | All | `require_source_access(query.source_id)` |
| `POST/DELETE /pipelines*`, `GET/POST/PATCH/DELETE /rules*` | Deny (`401`) | Deny (`403`) | Deny (`403`) | Allow | Admin-only presets and automation rules |

---

## 3. F.1 / F.4 Principal & Search-Job Handoff Contract

Defined in `backend/app/auth/contracts.py` for direct import by `F.1` (`backend/app/search/scope.py`, `planner.py`) and `F.4` (`backend/app/search/service.py`, `repository.py`, worker):

1. **`Principal` (`get_current_principal`):**
   - Exposes `user_id`, `username`, `role`, `is_admin`, and `permitted_source_ids: frozenset[str] | None` (`None` = admin wildcard).
2. **`resolve_permitted_source_ids(db, principal, requested_source_ids=None) -> ScopeResolutionResult` (F.1 Submission):**
   - Queries live `camera_permissions` from DB (never trusts stale client claims).
   - When `requested_source_ids` is `None`, returns all existing `VideoSource.id`s for `admin` or the intersection of live `camera_permissions` and `VideoSource` for `operator`/`investigator`.
   - When `requested_source_ids` is provided, partitions into `authorized_source_ids` and `denied_source_ids` so F.1 can reject unauthorized camera IDs (`403`) or record scope denial.
3. **`check_search_job_access(db, principal, *, job_owner_id, pinned_source_ids) -> tuple[bool, list[str]]` (F.4 Result Read & Evidence Access):**
   - Admins may inspect any search job; non-admins must satisfy `principal.user_id == job_owner_id` **and** retain live permission for every `source_id` in `pinned_source_ids` (re-evaluated at result read, media range, frame, crop, and evidence access so permission revocation takes effect immediately even for previously completed jobs).

### Unimplemented Routes Recorded as Future Integration Work
- **F.4 Durable Search Jobs (`POST /api/v1/search/jobs`, `GET /api/v1/search/jobs/{id}`, `POST /api/v1/search/jobs/{id}/cancel`):** Not yet implemented (`F.4` is `not_started`); must bind `job_owner_id=principal.user_id` and `pinned_source_ids` at submission and enforce `check_search_job_access()` on poll, results, and evidence links.
- **Investigator Case Export / Saved Investigations (`/api/v1/cases*`, `/api/v1/exports*`):** Not yet implemented (`I.4`/`OP.9` scope); must restrict creation/export to `investigator` and `admin` roles and re-verify `require_source_access()` for every clip/evidence item included in an export bundle.

---

## 4. Verification Commands & Actual Results

### 4.1 API & Database Verification (SQLite + PostgreSQL 17)

All API tests ran against isolated disposable databases (`tmp_path` / `.models/warehouse/j1_regression.db` / disposable `pgvector/pgvector:pg17` on `127.0.0.1:55439`) and fixture media (`timestamp_marker.mp4` / `public/demo.mp4`), with zero secrets or raw footage in logs.

| Check | Command | Exit | Outcome |
|---|---|---|---|
| Alembic head | `alembic.exe heads` | `0` | `j1a2b3c4d5e6 (head)` (single head on `e5f6a7b8c9d0`) |
| PostgreSQL 17 clean + populated migration (`e5f6a7b8c9d0` -> `j1a2b3c4d5e6`) | Disposable `pgvector/pgvector:pg17` on `127.0.0.1:55441` (`j1_wave_test` clean + `j1_wave_populated` seeded with `video_sources`, `stream_sessions`, `recordings`, `temporal_events`, `visual_observations` OP.4 provenance) | `0` | Clean upgrade -> `j1a2b3c4d5e6 (head)`; `POPULATED_UPGRADE_OK` with all seeded rows and OP.4 provenance (`tracker_config_hash`, `rule_config_hash`, `detector_release_id`, `rule_revision`, `geometry_revision`) intact + 5 J.1 tables created |
| Ruff & Frontend static checks | `ruff.exe check vision/ backend/ ml/`, `npm.cmd run lint`, `npx.cmd tsc --noEmit`, `npm.cmd run build` | `0` | All passed (`next build` 12/12 pages) |
| Focused Auth, Playback, Zones, Warehouse & OP.4 Regressions | `pytest.exe backend/tests/test_j1_auth.py backend/tests/test_op4_provenance.py backend/tests/test_b4_playback.py backend/tests/test_d2_zones.py backend/tests/test_warehouse.py -q` (disposable SQLite DB) | `0` | `14 passed` (`test_j1_auth.py` used `real_auth`; legacy suites used `conftest.py` test override) |

### 4.2 Browser Verification (Loopback `127.0.0.1:3129` -> `127.0.0.1:8123`)

- **Root Cause & Fix for Re-Login `/monitor` Failure:** Previously, `AppShell` rendered `<header><h1>{title}</h1></header>` and allowed page `useEffect`s to mount behind the Sign-In gate, firing unauthenticated `/metrics`/`/sources`/`/models` `401`s and letting the smoke test match `Platform Overview` before `POST /api/v1/auth/login` completed (aborting login with `net::ERR_ABORTED`). Moving the Sign-In gate into `AuthGate` (`app/layout.tsx`) and adding `authEpoch` in `lib/api.ts` resolved both issues.
- **Passed (Full Loopback Smoke):**
  1. Unauthenticated `/` renders `Sign in to FrameFlux` and `GET /api/v1/sources` returns `401`.
  2. UI sign-in (`POST /api/v1/auth/login` -> `200`) loads `Platform Overview`, `smokeadmin (admin)`, and survives `page.reload()`.
  3. Cookie-backed mutation CSRF enforcement: `POST /api/v1/sources` without `X-CSRF-Token` returns `403 Forbidden`; with `X-CSRF-Token` returns `201 Created`; `DELETE` returns `204 No Content`.
  4. Real `<video src="/api/v1/recordings/{id}/playback">` loads metadata and plays via `206 Partial Content` (`VIDEO_PLAYBACK_OK: status=206`).
  5. UI `Sign out` (`POST /api/v1/auth/logout` -> `200`) returns to the Sign-In gate and subsequent `GET /api/v1/sources` returns `401 Unauthorized`.
  6. Second login in same browser context (`POST /api/v1/auth/login` `200`, `GET /api/v1/auth/me` `200`) -> `/monitor` -> `POST /api/v1/sources/*/sessions` `202` -> `WS /api/v1/sessions/*/live` receives `status` (`ws_first_msg=status`) -> `POST /api/v1/sessions/*/media` `200` (`LIVE_SESSION_OK`).

### 4.3 WebSocket & WebRTC / LiveKit Verification

- **WebSocket (`WS /api/v1/sessions/{session_id}/live`):**
  - **API (`test_j1_auth.py`):** Verified `4401` before session lookup for unauthenticated callers, `4403` for unauthorized cross-camera callers, active camera-grant revocation (`4403`) and active session revocation (`4401`) within `ws_reauth_interval_s`, and uninterrupted second-viewer continuity.
  - **Browser (`smoke_browser.mjs`):** Verified `WS /api/v1/sessions/*/live` handshake + first `status` message after logout → re-login in the same browser context (`LIVE_SESSION_OK: ws_first_msg=status media=200`).
- **WebRTC / LiveKit (Isolated Linux Compose: `livekit/livekit-server:v1.8` + Linux API/Worker + Linux Chrome):**
  - **Identity Mismatch Fix (`backend/app/api/sessions.py`):** `/grant` minted the LiveKit publisher token with `f"{principal.username}-{session_id[:8]}"`, whereas `/media` previously passed `f"browser-{session_id[:8]}"` to `Camera.join(...)`, preventing the Python `livekit==1.3.0` subscriber from matching `participant.identity`. Unified both to `_publisher_identity(principal, session_id)`.
  - **SFU End-to-End Publish & Subscribe (Re-verified post-OP.4 merge):** With `livekit/livekit-server:v1.8`, Linux API (`127.0.0.1:8131`), Next.js (`3131`), and headless Google Chrome (`--use-fake-device-for-media-stream`) sharing the isolated Linux loopback network namespace (`127.0.0.1`, LAN access disabled), Chrome signed in, signed out, re-logged in, opened `/monitor`, connected `WS /api/v1/sessions/280b6b8a-3ab1-4824-a684-a607426729ae/live` (`wsFirstMsg="status"`), and published `video/VP8` via `/grant` (`200`) and `/media` (`200`) to the Python subscriber (`transport="live"`, `status="processing"`, `received_frames=21`, `completed_frames=6`).
  - **Grant & Playback Boundaries:** `POST /api/v1/sessions/280b6b8a-3ab1-4824-a684-a607426729ae/grant` returned `200` for `smokeadmin`, `401` for anonymous, and `403` for `smoke_inv_b` (`WEBRTC_GRANT_BOUNDARY_OK: anon=401 inv_b=403 admin=200`). Camera-scoped `GET /api/v1/recordings/smoke-rec-206/playback` (`Range: bytes=0-1023`) returned `206` for `smokeadmin`, `403` for `smoke_inv_b`, and `401` for anonymous.

### 4.4 Schema Merge Order
- `origin/dev` (`191c5b94ce25842232ffefbbe180bd8100aeaac5`, OP.4 head `e5f6a7b8c9d0`) has been merged into `work/warehouse-j1`. Single Alembic head `j1a2b3c4d5e6` now extends `e5f6a7b8c9d0` cleanly.
