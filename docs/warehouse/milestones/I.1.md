# Milestone I.1 — Warehouse Workstation Design & API Contract Audit

Status: **COMPLETED (Docs-Only Audit & Contract Specification; implementation deferred to I.2–I.5 per §20.1)**  
Branch: `work/warehouse-i1`  
Base Commit: `46a8d8f` (`origin/dev`, A.3 accepted, E.4 merged)  
Date: `2026-12-22`  
Spec References: `FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md` §13 (`I.1`, `I.2`) and §20.1 (`I.1` → `I.2`, linked package `OP.9`)

---

## 1. Executive Summary & Scope Boundaries

This document completes the **I.1** frontend audit, Stitch design-system reconciliation, reproducible Stitch-to-route mapping, component inventory, and UI-to-API contract validation against `dev` (`46a8d8f`) and the proposed **F.1** (`origin/work/warehouse-f1`) and **J.1** (`origin/work/warehouse-j1`) review branches.

- **Docs-only review:** No application source files were modified. All existing operator routes (`/`, `/warehouse`, `/monitor`, `/streams`, `/events`, `/search`, `/assistant`, `/pipelines`, `/settings`) remain untouched.
- **Deferred to I.2+:** Production search job UI (`/search` lifecycle, `useSearchJob` polling/cancellation) is deferred to **I.2** after **F.5** delivers real-footage ranked retrieval. Multi-pane playback/timeline/overlay workstation is deferred to **I.3**. P1 investigations and exports are deferred to **I.4** and remain hidden from navigation until implemented.
- **Stitch reference posture:** Stitch project `projects/7178819928023188603` (*FrameFlux CCTV Search Platform*, `DESIGN_V2`, 17 screens) and design system `assets/canvas_node_node_10049526963526643931` (*FrameFlux — Design System*) are treated as visual/UX reference only, not executable code or proof of backend capability. Temporary exports, signed download URLs, and credentials are excluded from Git.

---

## 2. Design System Reconciliation (Stitch vs. Implementation Decisions)

### 2.1 Token Mapping (`app/globals.css` → Warehouse Design System)

Existing `app/globals.css` uses Tailwind v4 (`@import "tailwindcss";`) and dark-first CSS variables (`--ff-*`), which align closely with the Stitch `FrameFlux — Operational Visual Intelligence` specification:

| Role | Existing `app/globals.css` (`dev`) | Stitch Design System (`canvas_node_node_10049526963526643931`) | I.1 Target Token | Source |
|---|---|---|---|---|
| App background | `#090c10` (`--ff-bg`) | `#090B0D` (`app-bg`) | `#090B0D` (`--ff-bg`) | Stitch-specified |
| Sidebar / rail | `#10151b` (`--ff-surface`) | `#0D1013` (`sidebar`) | `#0D1013` (`--ff-sidebar`) | Stitch-specified |
| Primary surface | `#10151b` (`--ff-surface`) | `#111519` (`surface`) | `#111519` (`--ff-surface`) | Stitch-specified |
| Elevated surface | `#151b23` (`--ff-surface-2`) | `#171C21` (`surface-elevated`) | `#171C21` (`--ff-surface-2`) | Stitch-specified |
| Subtle / primary border | `#252d38` (`--ff-border`) | `#1C232A` / `#252C33` | `#1C232A` / `#252C33` | Stitch-specified |
| Primary / secondary / muted text | `#f0f4f8` / `#94a3b8` | `#F1F4F6` / `#A0AAB5` / `#687582` | `#F1F4F6` / `#A0AAB5` / `#687582` | Stitch-specified |
| Primary accent | `#2dd4bf` (`--ff-accent`, teal) | `#43E6A0` (`primary`, emerald-mint) | `#43E6A0` (`--ff-accent`) + `#102B21` (`--ff-accent-surface`) | Stitch-specified |
| Semantic status | `#60a5fa` / `#34d399` / `#fbbf24` / `#f87171` | `#60A5FA` / `#43E6A0` / `#F5B942` / `#F87171` | Keep semantic tokens; always pair color with text/icon | Stitch-specified |
| Typography | `Inter` + `.font-mono-telemetry` (`tabular-nums`) | `Inter` + `JetBrains Mono` (`tabular-nums`) | Reuse `Inter` + `JetBrains Mono` (`tabular-nums`) | Stitch-specified |
| Motion | Tailwind defaults | `100ms` state, `180ms` enter, `120ms` exit, `prefers-reduced-motion` | Adopt Stitch timings; no decorative pulse | Stitch-specified |

### 2.2 Stitch-Specified Responsive Rules vs. Implementation Decisions

- **Specified in Stitch (`designMd` & 17 `1440 × 1024` HTML artboards):**
  - Persistent `224px` left sidebar (`w-[224px]`) and `52px` global top bar (`h-[52px]`), `8px` spacing grid (`gutter-xs: 4px` to `gutter-xl: 32px`), flat `1px` borders without drop shadows.
  - Multi-pane grid templates:
    - Search Results (`02`): `grid-cols-1 lg:grid-cols-[300px_1fr_300px]`
    - Advanced Refinement (`03`): `grid-cols-1 lg:grid-cols-[320px_1fr]`
    - Reference Image Search (`04`): `grid-cols-1 lg:grid-cols-[360px_1fr]`
    - Live Camera Monitoring (`05`): `grid-cols-1 md:grid-cols-2 lg:grid-cols-3`
    - Single Camera Detail (`06`): `grid-cols-1 lg:grid-cols-[1fr_340px]`
    - Investigation Detail (`08`): `grid-cols-1 lg:grid-cols-[300px_1fr_320px]`
    - Settings (`15`): `grid-cols-1 md:grid-cols-[220px_1fr]`
- **Implementation Decisions (Spec §13 & `AppShell.tsx`, not fully specified in Stitch HTML):**
  - `1920 × 1080` expansion (`340px` results list / `320px` evidence panel), `1280 × 800` laptop adaptation (default-collapsed `64px` icon rail + slide-over evidence drawer), and `< 768px` mobile drawer (`AppShell.tsx` `md:hidden` pattern).
  - Exact keyboard shortcuts (§7.1), `useVideoOverlayRect` `object-contain` scaling math (§3.2), and `useSearchJob` polling/generation-token behavior.

### 2.3 Voice & Evidence Copy Rules (Spec §13 & Stitch Design System)

1. Never display arbitrary confidence percentages (e.g., `87% match`) or ML engineering jargon (`embeddings`, `cosine similarity`, `vector distance`) in operator-facing search UI.
2. Distinguish evidence tiers explicitly: `Strong match`, `Possible match`, `Insufficient evidence`, alongside observed facts vs. unverified inferences.
3. Keep CCTV footage in natural color/contrast; use `#43E6A0` bounding boxes only when localization evidence exists (never on scene-level text matches without coordinates).

---

## 3. Existing Frontend Audit & Reusable Assets

### 3.1 Route & File Inventory (`origin/dev` @ `46a8d8f`)

| File | Lines | Current Responsibility | Reuse / Migration Disposition |
|---|---|---|---|
| `app/layout.tsx` | 22 | Root HTML/body (`#090C10`), generic metadata (`Real-Time Video Intelligence`) | Update metadata to warehouse workstation title in I.2; keep dark class |
| `app/globals.css` | 46 | Tailwind v4 + `--ff-*` CSS vars + `.font-mono-telemetry` | Extend with Stitch surface/accent tokens |
| `components/layout/AppShell.tsx` | 257 | Collapsible desktop sidebar (`240px`/`64px`), mobile drawer, `/health/ready` 6s poll | **Reuse shell pattern**; align width (`224px`/`64px`), `52px` top bar, and warehouse nav |
| `app/page.tsx` | 260 | Overview KPIs, recent temporal events, sources | Preserve as `/overview` (or admin overview) when `/` redirects to `/search` in I.2+ |
| `app/search/page.tsx` | 149 | Legacy `POST /api/v1/search` (`ILIKE`) + retained keyframe grid | **Replace in I.2** with durable warehouse search; keep legacy behind compatibility flag if needed |
| `app/warehouse/page.tsx` | 243 | Scan CSV import + SKU movement lookup + `EvidenceClip` player | Preserve active SKU/scan workflow; **reuse `EvidenceClip` seek/clamp/error pattern** |
| `app/monitor/page.tsx` | 982 | Live/file/RTSP stream playback, WebSocket + LiveKit, canvas overlays, zone/line editor | **Do not rewrite wholesale**; extract pure overlay coordinate transform & playback hooks |
| `app/monitor/Diagnostics.tsx` | 63 | Polls `GET /api/v1/sessions/{id}` every 1500ms with `AbortController` | **Reuse `AbortController` polling pattern** for `useSearchJob` and camera health |
| `app/events/page.tsx` & `Review.tsx` | 221 / 77 | Event table + `<dialog>` review modal with `<video>` seek & `playbackStatus()` | **Reuse `playbackStatus()`** (`available`/`expired`/`missing`/`not_recorded`/`unknown`) and `<dl>` metadata layout |
| `app/streams/page.tsx` | 170 | Source registration & management | Evolve into **Camera Sources** (I.4) |
| `app/assistant/page.tsx` | 98 | Legacy `POST /api/v1/assistant` Q&A | Keep behind admin/legacy flag; exclude from primary warehouse nav |
| `app/pipelines/page.tsx` | 208 | Legacy pipeline presets & automation rules | Keep behind admin/legacy flag; exclude from primary warehouse nav |
| `app/settings/page.tsx` | 72 | Local configuration view | Evolve into **Settings** (I.4/J) |

### 3.2 Critical Audit Finding: Overlay Coordinate Transform Bug in `app/monitor/page.tsx`

In `app/monitor/page.tsx` (`redrawCanvas`, lines 117–218), normalized coordinates (`[0..1]`) are multiplied directly by `canvas.getBoundingClientRect()` (`w = rect.width`, `h = rect.height`). When a `<video>` uses `object-contain` and its aspect ratio differs from the container (letterboxing/pillarboxing), overlays drift from the actual video content.

**I.1 Contract for Extraction:** Extract a pure, unit-tested helper/hook `useVideoOverlayRect` before I.3:
- Compute contain scale: `s = Math.min(containerW / videoW, containerH / videoH)`
- Compute content origin: `originX = (containerW - videoW * s) / 2`, `originY = (containerH - videoH * s) / 2`
- Map normalized `[x, y]` → `[originX + x * videoW * s, originY + y * videoH * s]`
- Respect upright rotation (`rotation_applied_deg` from `PredictionMessage`) and resize/`fullscreenchange` events.
- Sync playback overlays via `requestVideoFrameCallback` (with `timeupdate` fallback) and hide stale boxes when `|mediaTime - obsTime| > tolerance` or during seek/gap.

---

## 4. Reproducible Stitch Mapping & Component Inventory

### 4.1 Stitch Screen Resource Mapping (`projects/7178819928023188603`)

- **Project:** `projects/7178819928023188603` (*FrameFlux CCTV Search Platform*)
- **Design System:** `assets/canvas_node_node_10049526963526643931` (*FrameFlux — Design System*)

| # | Stitch Screen Title | Stable Stitch Screen ID (`projects/7178819928023188603/screens/...`) | HTML Resource ID (`.../files/...`) | Target Route | Workflow / Feature | Phase |
|---|---|---|---|---|---|---|
| 01 | `01 — Search Home` | `node_7346196943338286862` | `node_7346196943338286862` | `/search` | Query composer, scope chips, coverage summary, suggested/recent searches | **I.2** |
| 02 | `02 — Search Results` | `node_2083186061004212140` | `node_2083186061004212140` | `/search?job=<id>` | 3-pane ranked results, central player/timeline, evidence panel | **I.2 / I.3** |
| 03 | `03 — Advanced Search Refinement` | `node_4484897356527743657` | `node_4484897356527743657` | `/search` (refinement panel) | Camera/time/object/zone refinement filters | **I.2 / I.3** |
| 04 | `04 — Reference Image Search` | `node_16007608962220660889` | `node_16007608962220660889` | `/search` (gated attachment) | Reference image + region crop similarity search | **I.3 / G.3** (gated) |
| 05 | `05 — Live Camera Monitoring` | `node_10016861099244007497` | `node_10016861099244007497` | `/cameras` | Live grid (1×1 pilot before 2×2), stream & indexing status | **I.4** |
| 06 | `06 — Single Camera Detail` | `node_38624863594013419` | `node_38624863594013419` | `/cameras/[id]` | Live vs. recorded toggle, 24h coverage bar, recent indexed moments | **I.4** |
| 07 | `07 — Investigations Overview` | `node_2588550998934710522` | `node_2588550998934710522` | `/investigations` | Case list, status filters (`open`/`review`/`resolved`/`archived`) | **P1 (I.4)** (hidden) |
| 08 | `08 — Investigation Detail` | `node_3176589765717322647` | `node_3176589765717322647` | `/investigations/[id]` | Chronological evidence timeline, notes, bounded MP4+JSON export | **P1 (I.4)** (hidden) |
| 09 | `09 — Saved Evidence` | `node_1196388951330254667` | `node_1196388951330254667` | `/evidence` | Saved clips/frames grid, download, delete | **P1 (I.4)** (hidden) |
| 10 | `10 — Search History` | `node_13721238727257571745` | `node_13721238727257571745` | `/history` | Past search jobs (only if persisted & authorized per principal) | **I.2 / I.4 / J.1** |
| 11 | `11 — Camera Sources` | `node_13392281070466809044` | `node_13392281070466809044` | `/admin/sources` | Camera inventory, connection test, recording/indexing status | **I.4** |
| 12 | `12 — Add Camera Wizard` | `node_13791996729601801114` | `node_13791996729601801114` | `/admin/sources/new` | RTSP onboarding, connection test, zone drawing, indexing config | **I.4** |
| 13 | `13 — Storage & Indexing` | `node_38624863594013855` | `node_38624863594013855` | `/admin/storage` | Real DB/disk utilization, retention, per-camera coverage & reindex | **I.4** |
| 14 | `14 — System Health` | `node_14520161496240300953` | `node_14520161496240300953` | `/admin/health` | Core service readiness, queue/FPS/latency telemetry | **I.4** |
| 15 | `15 — Settings` | `node_845927479013634684` | `node_845927479013634684` | `/settings` | Privacy/deployment mode, RBAC/audit policies, inference config | **I.4 / J.1** |
| 16 | `16 — Authentication` | `node_5869273396796983532` | `node_5869273396796983532` | `/login` | Username/password sign-in (`POST /api/v1/auth/login`) | **J.1** |
| 17 | `17 — Initial Setup & Onboarding` | `node_7339852696507970549` | `node_7339852696507970549` | `/setup` | First-run bootstrap & initial camera indexing progress | **J.1 / J.2** |

### 4.2 Proposed Shared Components (`components/warehouse/` & `lib/hooks/`)

| Component / Hook | Path | Responsibility |
|---|---|---|
| `SearchComposer` | `components/warehouse/SearchComposer.tsx` | Multiline query textarea (`Enter` submit, `Shift+Enter` newline, `⌘K`/`/` focus), example query chips, optional gated reference-image slot, disabled state on empty query or 0 authorized cameras |
| `ScopeFilters` | `components/warehouse/ScopeFilters.tsx` | Camera group/multi-select, aware local date/time range (default last 24h), zone selector, resolved-scope chips showing actual UTC/local bounds |
| `CoverageSummary` | `components/warehouse/CoverageSummary.tsx` | Per-camera recorded vs. indexed coverage bar, missing intervals + reasons, `searchable=false` warning and reindex link (when authorized) |
| `ResultList` | `components/warehouse/ResultList.tsx` | Ranked clip cards (thumbnail from authorized `/frame` or `/crop`, camera name, local capture timestamp, duration, `MatchStatus`, playback availability), keyboard `ArrowUp`/`ArrowDown` selection |
| `VideoPlayer` | `components/warehouse/VideoPlayer.tsx` | Range-capable `<video>` (`playback_url`), metadata-loaded offset seek & duration clamp, 0.5/1/1.5/2× speed, fullscreen, overlay toggle, multi-part playlist or split-clip handling, H.265/410/404 fallback |
| `Timeline` | `components/warehouse/Timeline.tsx` | Recorded intervals, indexed intervals, selected match, ±2s context, explicit gaps, playhead, capture clock label; click resolves UTC → recording offset |
| `EvidencePanel` | `components/warehouse/EvidencePanel.tsx` | Collapsible right inspector: observed facts vs. inference, supporting keyframes, source/interval/coverage metadata, model/index version in expandable details, gated save/export actions |
| `MatchStatus` | `components/warehouse/MatchStatus.tsx` | Accessible badge (`Strong match`, `Possible match`, `Insufficient evidence`, `Unverified`) with icon + text (never color-only) |
| `useVideoOverlayRect` | `lib/hooks/useVideoOverlayRect.ts` | Pure `object-contain` rect + rotation transform + `requestVideoFrameCallback` sync |
| `useSearchJob` | `lib/hooks/useSearchJob.ts` | **(I.2)** `POST` job, generation-token stale-response guard, `AbortController` polling (500–1000ms), exponential backoff on transient errors, cancel action |

---

## 5. Warehouse Workflow, API Mapping & Dependency Status

### 5.1 End-to-End Flow & Dependency Classification

Each backend/contract dependency is labeled as:
- **Available on `dev`** (`origin/dev` @ `46a8d8f`),
- **Proposed on a review branch** (`origin/work/warehouse-f1` or `origin/work/warehouse-j1`), or
- **Scheduled for a future milestone** (`F.2`–`F.5`, `G.2`–`G.3`, `I.4`).

| Workflow Step | Available on `dev` (`46a8d8f`) | Proposed on Review Branch (`F.1` / `J.1`) | Scheduled for Future Milestone |
|---|---|---|---|
| **1. Query & Scope** | `GET /api/v1/sources` (`config.zones`), `GET /api/v1/sources/{id}/zones` | **F.1 (`origin/work/warehouse-f1`):** `SearchRequest` (`query`, `camera_ids`, `zone_ids`, `start_at`, `end_at`, `reference_image_id`, `verify`, `limit`, `dst_disambiguation`), `SearchPlan`, `ResolutionDetails`, `ScopeConflict`, `TimeIntervalUTC`, `PlanStatus`<br>**J.1 (`origin/work/warehouse-j1`):** `Principal`, `resolve_permitted_source_ids` | **F.4:** HTTP route wiring `SearchRequest` → `POST /api/v1/search/jobs` |
| **2. Search Job Lifecycle** | `GET /api/v1/sources/{id}/coverage?start=...&end=...` (distinct recorded/indexed spans & gaps) | **J.1 (`origin/work/warehouse-j1`):** `check_search_job_access` (owner + live camera permission recheck) | **F.4:** `POST /api/v1/search/jobs` (202, idempotency key, 429 cap), `GET /api/v1/search/jobs/{id}` (stages, counts, scoped coverage, `searchable` flag), `POST .../cancel` |
| **3. Ranked Results** | Legacy `POST /api/v1/search` (`TemporalEvent` `ILIKE`) & `POST /api/v1/warehouse/movements` (SKU-only) — *not for general semantic search* | — | **F.2 / F.3 / F.5:** Ranked, deduplicated clip intervals (`recording_id` / multi-part playlist, `start_at`, `end_at`, `offset_us`, `rank`, `match_status`, `evidence_summary`, `supporting_observation_ids`) |
| **4. Selected Recording & Offset** | `GET /api/v1/sources/{id}/playback/resolve?capture_at=...`, `GET /api/v1/recordings/{id}/playback` (200/206 `Accept-Ranges: bytes`), `GET /api/v1/recordings/{id}/frame?offset_us=...` | **J.1 (`origin/work/warehouse-j1`):** `require_any_authenticated` + `require_source_access` on all recording/playback/frame routes | **F.3 / F.5:** Multi-segment playlist or split-clip contract for intervals spanning archive files |
| **5. Timeline** | `GET /api/v1/sources/{id}/recordings`, `GET /api/v1/sources/{id}/coverage`, `GET /api/v1/sources/{id}/playback/resolve` | **J.1 (`origin/work/warehouse-j1`):** `require_source_access` on `/recordings` and `/coverage` | **F.4 / F.5:** Scoped coverage & match bounds aligned to active `index_version` |
| **6. Evidence & Uncertainty** | `GET /api/v1/recordings/{id}/observations` (`bbox_xyxy`, `offset_us`, `crop_url`, `clock_quality`), `GET /api/v1/observations/{id}/crop` | **J.1 (`origin/work/warehouse-j1`):** `require_source_access` on observations & crops | **F.5:** Grounded observation IDs per clip; **G.2:** VLM `VerificationResult`; **G.3:** Reference-image search; **I.4:** Investigations/exports |

### 5.2 TypeScript Contract Alignment (`types/contracts.ts` & `lib/api.ts`)

- Existing `types/contracts.ts` covers real-time `PredictionMessage`, `TemporalEventContract`, `StreamHealthContract`, `ZoneConfig`, and `LineConfig`.
- `lib/api.ts` currently types legacy `ApiEvent`, `ApiEvidenceItem`, `ApiSource`, and `SessionDiagnostics`, but has **no types** for `recordings.py` (`/recordings`, `/coverage`, `/playback/resolve`, `/observations`) or F.1/F.4/F.5 search contracts.
- **I.2 Prerequisite:** Add strict TypeScript interfaces (no `any`) for `RecordingItem`, `CoverageResponse`, `PlaybackResolution`, `VisualObservationItem`, `SearchRequest` (matching F.1 `backend/app/search/contracts.py`), `SearchJobResponse`, and `SearchResultClip`.

### 5.3 Auth Compatibility Matrix for Existing Flows When J.1 Lands

Inspecting `origin/work/warehouse-j1` (`backend/app/auth/dependencies.py`, `backend/app/api/auth.py`, `recordings.py`, `sessions.py`, `sources.py`, `warehouse.py`, `events.py`, `evidence.py`) reveals five compatibility requirements for existing browser flows:

1. **CSRF Header on State-Changing Requests (`lib/api.ts`, `app/warehouse/page.tsx`, `app/monitor/page.tsx`):**
   - J.1 enforces `x-csrf-token` matching `principal.csrf_token` on all non-safe (`POST`/`PATCH`/`DELETE`) requests authenticated via `HttpOnly` session cookie.
   - `lib/api.ts` (`request()`) and `app/warehouse/page.tsx` (`post()`) currently do not attach `x-csrf-token` and will receive `403 CSRF token missing or invalid` once J.1 is enabled unless updated to read the CSRF token from `/api/v1/auth/me` or login state.
2. **Native `<video>` and `<img>` Media Requests:**
   - `EvidenceClip` (`app/warehouse/page.tsx`), `Review.tsx` (`app/events/Review.tsx`), `app/search/page.tsx`, and future `VideoPlayer` load `/api/v1/recordings/{id}/playback`, `/api/v1/uploads/{id}`, `/api/v1/recordings/{id}/frame`, `/api/v1/observations/{id}/crop`, and `/api/v1/evidence/{id}/file`.
   - Browser media tags cannot send `Authorization: Bearer` headers; they depend on same-origin `HttpOnly` session cookies flowing through `next.config.ts` `/api/v1/:path*` rewrites. Because `<video>`/`<img>` `onError` does not expose HTTP `401`/`403` vs. `404`/`410`, playback components must distinguish auth/permission failures via API preflight or error state.
3. **Live Monitor WebSocket (`app/monitor/page.tsx` lines 325–328):**
   - `app/monitor/page.tsx` rewrites `localhost`/`127.0.0.1` WebSocket URLs directly to `NEXT_PUBLIC_FRAMEFLUX_WS_HOST ?? "127.0.0.1:8123"`.
   - J.1's `authenticate_websocket` checks `websocket.headers.get("origin") in settings.allowed_origins` and reads the session cookie (or `Authorization` header, which browser `new WebSocket()` cannot set). `settings.allowed_origins` must include the Next.js origin (e.g. `http://127.0.0.1:3000`), and the session cookie must be present for `127.0.0.1` so the WS handshake does not close with `4403`/`4401`.
4. **Live Monitor Session & LiveKit Grants (`sessions.py`):**
   - `POST /sources/{id}/sessions`, `DELETE /sessions/{id}`, `POST /sessions/{id}/grant`, `POST /sessions/{id}/media`, and `POST /sessions/{id}/frame` require `admin` or `operator` (`require_operator_or_admin`), `require_source_access`, and `x-csrf-token`. Users with `investigator` role will receive `403` on live monitor controls.
5. **Global Readiness & Unauthenticated Polling (`AppShell.tsx`, `app/page.tsx`):**
   - `AppShell.tsx` polls `/api/v1/health/ready` (public), while `app/page.tsx` polls `/api/v1/metrics`, `/api/v1/sources`, and `/api/v1/events` (authenticated under J.1). Frontend fetchers must handle `401` by routing to `/login` rather than displaying `"Backend unavailable"`.

---

## 6. Agreed Workstation States & Error Handling

| State | Trigger / Condition | Required UI Behavior & Copy |
|---|---|---|
| **Loading / Searching** | Job in `queued`, `planning`, `retrieving`, `grouping`, or `verifying` | Show current stage label and indeterminate progress (never fake `%`); provide `Cancel search` button; guard against stale responses via generation token |
| **Empty (Full Coverage)** | `completed`, `results.length === 0`, all scoped cameras `searchable=true` with no gaps | Copy: *"No matching footage found in the selected scope."* Show resolved camera/time chips and prompt to broaden time range or refine terms; never claim event absence |
| **Partial Coverage** | `completed` with coverage gaps, `indexing_lag > threshold`, or degraded retrieval channel | Banner: *"Some footage could not be searched."* List affected cameras, missing UTC/local intervals, and reasons (e.g., `recording_unavailable`, `camera_offline`, `unindexed`); show reindex link if authorized |
| **Offline / Unindexed** | Camera `disconnected`/`failed`, `searchable=false`, or backend `/health/ready` unreachable | Distinct camera-offline badge per source; if backend unreachable, show non-blocking alert banner with retry; disable search when 0 cameras are authorized |
| **Expired / Missing Evidence** | HTTP `410` (`expired`), `404` (`missing`), `409` (`not_ready`), or `not_recorded` | Reuse `playbackStatus()` mapping: *"Recording has expired"*, *"Recording file missing"*, *"Live session was not recorded"*; hide `<video>` element and preserve metadata/audit context |
| **Permission Denied** | HTTP `401` (unauthenticated) or `403` (unauthorized camera/job/media) | Redirect to sign-in on `401`; show explicit *"Access restricted for this camera or search job"* on `403` without leaking camera names, thumbnails, or counts |

---

## 7. Keyboard Navigation & Responsive Layout

### 7.1 Keyboard Navigation Contract

- **Global / Composer:** `⌘K` or `/` focuses search input; `Enter` submits query (`Shift+Enter` inserts newline); `Escape` closes active modal/drawer and returns focus to trigger.
- **Result List:** `ArrowUp` / `ArrowDown` moves active selection and updates player/timeline/evidence panel; `Home` / `End` jumps to first/last result.
- **Player & Timeline:** `Space` or `K` toggles play/pause; `J` / `L` or `ArrowLeft` / `ArrowRight` seeks `-5s` / `+5s`; `O` toggles AI bounding-box overlays; `F` toggles fullscreen; `M` toggles mute.
- **Accessibility:** All interactive elements have visible `:focus-visible` outlines (`#43E6A0`), `aria-live="polite"` on search status/result counts, and `role="alert"` on error banners.

### 7.2 Responsive Breakpoints

| Viewport | Sidebar | Results List | Central Player + Timeline | Evidence Panel |
|---|---|---|---|---|
| `1920 × 1080` (Control Room) | `224px` expanded | `340px` fixed | Flexible (`1fr`), maximized video | `320px` expanded |
| `1440 × 900` (Default Desktop) | `224px` collapsible | `300px` fixed | Flexible (`1fr`) | `280–300px` collapsible |
| `1280 × 800` (Laptop) | `64px` icon rail (collapsed default) | `280px` fixed | Flexible (`1fr`) | Collapsed into slide-over drawer / toggle |
| `< 768px` (Mobile / Tablet) | Slide-out drawer | Stacked below player | Full-width `16:9` | Stacked below list |

---

## 8. Recorded Decisions & Unresolved Contract Questions

### 8.1 Decisions Recorded in I.1

1. **Preserve active routes:** Keep `/`, `/warehouse`, `/monitor`, `/streams`, `/events`, `/search`, `/assistant`, `/pipelines`, `/settings` operational until I.2/I.3 gates pass; `/assistant` and `/pipelines` will be moved behind admin/legacy flags in I.2+.
2. **P1 features gated:** Stitch screens `07`–`09` (Investigations, Saved Evidence) and `04` (Reference Image Search) will not appear in primary navigation until their backing endpoints (I.4 / G.3) are implemented.
3. **Fix overlay math before I.3:** Extract `useVideoOverlayRect` from `app/monitor/page.tsx` to enforce `object-contain` content-rect scaling and `requestVideoFrameCallback` synchronization.
4. **No `any` or fabricated demo data:** All production search/coverage views must use strict TypeScript contracts and never fall back to synthetic mock results.

### 8.2 Unresolved Contract Questions (Assigned to Owning Milestones)

| ID | Question | Owning Milestone |
|---|---|---|
| `Q-I1-01` | Will multi-segment search results (spanning >1 `Recording` file) return a `parts[]` playlist array or split into separate result items? | **F.3 / F.5** |
| `Q-I1-02` | What exact `match_status` enum values will F.5 emit before G.2 VLM verification is enabled (`candidate` / `unverified` vs. `possible` / `strong`)? | **F.5 / G.2** |
| `Q-I1-03` | Will `GET /api/v1/search/jobs/{id}` embed the full `CoverageSummary` per camera inline, or return a summary + link to `/sources/{id}/coverage`? | **F.4** |
| `Q-I1-04` | How will facility timezone (e.g. `Asia/Karachi`) be exposed to the frontend (`GET /api/v1/health/ready`, `/settings`, or search plan response)? | **F.1** |
| `Q-I1-05` | Will search jobs / recent searches be persisted and scoped per principal (for Stitch screen `10 — Search History`), and what retention applies? | **F.4 / J.1** |
| `Q-I1-06` | What is the exact frame-sync tolerance (ms) between `VisualObservation.offset_us` and `<video>.currentTime` before hiding stale bounding boxes during playback? | **I.3** |

---

## 9. Verification Results (`frameflux-i1` on `work/warehouse-i1`)

| Check | Command | Result | Notes |
|---|---|---|---|
| Lockfile install | `npm ci` | **Passed** (`exit 0`, 369 packages) | Installed in isolated `frameflux-i1` checkout (`node_modules/` gitignored) |
| ESLint | `npm run lint` (`eslint`) | **Passed** (`exit 0`, 0 errors) | Baseline clean; docs-only change |
| TypeScript | `npx tsc --noEmit` | **Passed** (`exit 0`, 0 errors) | Baseline clean; docs-only change |
