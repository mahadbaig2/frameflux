# Milestone J.1 — Authentication, RBAC, and Camera-Scoped Access

Status: **Implemented & Verified in Isolated Test Suite (`OP.9` and `J.2–J.4` remain pending before `S9` / LAN exposure)**  
Starting `origin/dev` SHA: `46a8d8f` (after `A.3` accepted at `6a0dc1f` and `S4` gate closure)  
Work branch: `work/warehouse-j1`  
New Alembic Head: `j1a2b3c4d5e6` (additive on `e4a2b9d1c603`)  
Evaluation Date: `2026-12-22`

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
- **No Production Test Principal Bypass:** `backend/app/` enforces deny-by-default authentication on all non-health routes. Legacy non-auth pytest suites use a test-only `dependency_overrides` fixture in `backend/tests/conftest.py`, while `backend/tests/test_j1_auth.py` (`@pytest.mark.real_auth`) clears overrides and exercises full end-to-end auth.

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

All tests ran against isolated disposable SQLite databases (`tmp_path` / `.models/warehouse/j1_regression.db`) and fixture media (`timestamp_marker.mp4` / `public/demo.mp4`), with zero secrets or raw footage in logs.

| Check | Command | Exit | Outcome |
|---|---|---|---|
| Alembic head check | `.venv\...\alembic.exe heads` | `0` | `j1a2b3c4d5e6 (head)` |
| Ruff lint | `ruff.exe check backend/ vision/ benchmarks/` | `0` | `All checks passed!` |
| J.1 Auth & Camera Isolation (`real_auth`) | `pytest.exe backend/tests/test_j1_auth.py -v` | `0` | `1 passed` (bootstrap, rate-limit, CSRF, 2-cam A/B isolation, Range `206`/`403`, frames, crops, events, evidence, legacy search, WS `4401`/`4403`, LiveKit grant, immediate permission revocation, F.1/F.4 contract, logout `401`, expired session `401`, audit log redaction) |
| Backend Regression Suite | `pytest.exe backend/tests/test_api.py backend/tests/test_b4_playback.py backend/tests/test_d2_zones.py backend/tests/test_warehouse.py backend/tests/test_j1_auth.py -q` | `0` | `13 passed, 3 warnings` |
