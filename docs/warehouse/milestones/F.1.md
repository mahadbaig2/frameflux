# Milestone F.1 — Query Planning and Search Scope (`F.1`)

Status: **IN PROGRESS (Implementation & unit/handoff verification complete; pending review & `ML.9` / `J.1` closure)**
Starting `origin/dev` SHA: `87a2427d5f04df3387bfe51bba1ad7d51bcf9578` (verified `A.3` accepted at `6a0dc1ffdc84a41e0027730b0f44e572f9a2e7e2`)
Work branch: `work/warehouse-f1`
Evaluation Date: `2026-12-22`

---

## 1. Typed Planning Contract (`backend/app/search/contracts.py`)

Implemented distinct from legacy `backend/app/api/evidence.py::SearchRequest` (which remains untouched for backwards compatibility):

- **`SearchRequest`** (`extra="forbid"`, `str_strip_whitespace=True`):
  - `query`: non-blank string, length `1..1000`
  - `camera_ids`: optional non-empty list of validated identifiers (`[A-Za-z0-9_.:-]{1,64}`), deduplicated
  - `zone_ids`: optional non-empty list of validated identifiers, deduplicated
  - `start_at`, `end_at`: optional timezone-aware ISO-8601 `datetime`s; enforces `start_at < end_at`
  - `reference_image_id`: optional validated identifier
  - `verify`: `bool = False`
  - `limit`: `int` in `1..50` (default `20`)
  - `dst_disambiguation`: `DstDisambiguationPolicy` (`raise` | `earliest` | `latest`, default `raise`)
- **`PrincipalContext`**: explicit authorization boundary (`principal_id`, `authorized_camera_ids`, `is_admin`) resolved before retrieval planning.
- **`SearchPlan`** (`extra="forbid"`, `frozen=True`):
  - `plan_version = "f1.v1"`
  - `status`: `PlanStatus` (`ready` | `needs_clarification` | `unsupported_intent` | `unauthorized` | `no_authorized_cameras`)
  - `executable`: `bool` (`True` iff `status == "ready"`)
  - `raw_query`, `semantic_query`, `lexical_hints`, `event_type_hints`
  - `needs_temporal_verification`, `temporal_verification_reasons`
  - `time_interval`: `TimeIntervalUTC` (`[start_utc, end_utc)` half-open, `source`, `clamped_to_retention`, `retention_floor_utc`, `facility_timezone`, `local_label`)
  - `authorized_camera_ids`, `resolved_zone_ids`
  - `resolution_details`: `ResolutionDetails` (applied camera/zone IDs & names, sources, `ScopeConflict` entries, retention warnings) for future operator UI scope chips
  - `clarification_reason`, `unsupported_intent_reason`

---

## 2. Scope Resolution & Evidence Boundary (`scope.py`, `planner.py`)

- **Authorization first:** `resolve_camera_scope()` intersects `principal.authorized_camera_ids` with configured cameras before planning. Empty permitted sets return `no_authorized_cameras`; unauthorized camera or zone selections return `unauthorized`.
- **Facility timezone & DST:** `settings.facility_timezone` (default `UTC`, configurable via `FRAMEFLUX_FACILITY_TIMEZONE`) is resolved via `zoneinfo.ZoneInfo`. Tested with `Asia/Karachi` (`UTC+05:00`) across local midnight and `America/New_York` across spring-forward (nonexistent `02:30`, 23h day) and fall-back (ambiguous `01:30`, 25h day).
- **Documented time windows:** `today`, `yesterday`, `morning` (`06:00–12:00`), `afternoon` (`12:00–18:00`), `evening` (`18:00–22:00`), plus default `24h` (`settings.search_default_window_hours`) clamped to `settings.search_retention_days` (`30` days default).
- **Precedence & conflicts:** Explicit `camera_ids`, `zone_ids`, and `start_at`/`end_at` take precedence over query-text mentions and record `ScopeConflict` items in `resolution_details.conflicts`.
- **Evidence boundary:** Appearance and action text (including `"carrying"`) is preserved in `semantic_query` while setting `needs_temporal_verification = True`. Mechanical fault claims and biometric/face-recognition identity requests return `unsupported_intent`. Raw query text is treated strictly as data.

---

## 3. ML.9 & F.5 Handoff (`scripts/warehouse/evaluate_f1_planner.py`, `reports/F.1/pilot_planner_handoff.json`)

- Exercised all `10` queries in `tests/fixtures/warehouse/pilot_queries.json`:
  - **`dev` split (`3` queries):** `q02_appearance_attribute`, `q03_named_zone`, `q06_movement_transition`, `q10_sku_linked_movement` (`4` queries total in `dev`, `6` in `val` — `10/10` planner expectations matched).
  - **`independent_test_query_ids`:** `[]` (kept strictly distinct from future independent test set).
  - **Retrieval metrics:** `pending_f2_f5` until real retrieval channels run in F.2–F.5.

---

## 4. Verification Commands & Actual Results

| Check | Command | Exit | Outcome |
|---|---|---|---|
| F.1 Pilot Handoff | `$env:PYTHONPATH='.'; python scripts/warehouse/evaluate_f1_planner.py` | `0` | `10/10` matched (`reports/F.1/pilot_planner_handoff.json`) |
| `pytest` (F.1 + A.3 + contracts) | `python -m pytest backend/tests/test_f1_search_planner.py vision/tests/test_a3_registry.py vision/tests/test_contracts.py -v` | `0` | `11 passed` |
| `ruff check` | `python -m ruff check backend/app/search backend/app/core/config.py backend/tests/test_f1_search_planner.py scripts/warehouse/evaluate_f1_planner.py` | `0` | `All checks passed!` |
| Registry validation | `python scripts/validate_warehouse_registry.py` | `0` | `6` sources, `4` fixtures, `10` queries, `84` tracker records |
| Whitespace check | `git diff --check` | `0` | Clean |

---

## 5. Open Integration Dependencies & `J.1` / `F.4` Boundary

- **`J.1` (Auth & Scope Enforcement) -> `F.4` (`POST /api/v1/search/jobs`):**
  - F.1 remains independently callable with an explicit `PrincipalContext(principal_id, authorized_camera_ids, is_admin)`.
  - When `F.4` exposes the public search job API and `J.1` is active, the HTTP dependency layer must derive `PrincipalContext` **server-side** from the authenticated caller identity (session/JWT/API key + `camera_permissions` / source ownership), never from client-supplied headers or request body fields, and pass that server-derived `PrincipalContext` into `plan_search_query()` before enqueuing or executing any retrieval job.
  - Planner error responses for `UNAUTHORIZED` and `NO_AUTHORIZED_CAMERAS` omit inaccessible camera/zone IDs and names so existence is never leaked.
- **`E.4` / `F.2` (Retrieval Channels):** Model execution, SQL/pgvector retrieval, ranking, and search job execution belong to F.2–F.4.
- **`ML.9` (Expanded Search Benchmark):** Retrieval metrics (`Recall@1`, `Recall@5`, `MRR`, `AbstentionAccuracy`, `CitationValidity`) remain pending until F.2–F.5.

---

## 6. Local-Time Range Validation Fix (PR #11 Review)

- **Reproducer:** `today between 27:00 and 29:00` and `today between 09:65 and 10:00` previously passed regex-captured digit pairs straight to `datetime.time()`, raising uncaught `ValueError`.
- **Fix:** Added `_parse_local_time_component()` in `backend/app/search/scope.py` to validate `0 <= hour <= 23`, `0 <= minute <= 59`, and `0 <= second <= 59`, raising `ScopeResolutionError(PlanStatus.NEEDS_CLARIFICATION, ...)` so `plan_search_query()` returns a typed, non-executable `SearchPlan`.
- **CI Baseline Note:** `origin/dev` (`0aa54bcf83417ab68e48a26625926070f7ae4131`) merged the CI fixture repair (PR #13); `work/warehouse-f1` is updated from that baseline.

---

## 7. Non-Disclosure Semantics for Unavailable Camera & Zone References

- **Uniform non-executable response:**
  - Any unavailable explicit `camera_ids` or query-text camera reference (whether an unauthorized configured camera or an unknown camera/alias) returns `PlanStatus.UNAUTHORIZED`, `executable=False`, `authorized_camera_ids=()`, `resolved_zone_ids=()`, `time_interval=None`, `resolution_details=None`, and `"One or more requested cameras are not authorized or unavailable."`.
  - Any unavailable explicit `zone_ids` entry (whether unknown or belonging to an unauthorized camera) returns `PlanStatus.UNAUTHORIZED`, `executable=False`, `authorized_camera_ids=()`, `resolved_zone_ids=()`, `time_interval=None`, `resolution_details=None`, and `"One or more requested zones are not authorized or unavailable."`.
  - Camera/zone mismatches among **authorized** resources preserve `PlanStatus.NEEDS_CLARIFICATION` (`"One or more requested zones do not belong to the selected cameras."`), and genuine ambiguity among authorized camera/zone aliases preserves `PlanStatus.NEEDS_CLARIFICATION`.
  - Mixed authorized + unavailable camera queries fail closed (`PlanStatus.UNAUTHORIZED`) and never broaden to authorized or all-authorized cameras.
  - Explicit `camera_ids` / `zone_ids` take precedence over unavailable query-text references without leaking inaccessible names into `resolution_details.conflicts`.
