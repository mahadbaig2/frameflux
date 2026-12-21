# Milestone I.1 — Warehouse Workstation Design & API Contract Audit

Status: **COMPLETED (Audit & Contract Specification; implementation deferred to I.2–I.5 per §20.1)**  
Branch: `work/warehouse-i1`  
Base Commit: `46a8d8f` (`origin/dev`, A.3 accepted, E.4 merged)  
Date: `2026-12-22`  
Spec References: `FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md` §13 (`I.1`) and §20.1 (`I.1` → `I.2`, linked package `OP.9`)

---

## 1. Executive Summary & Scope Boundaries

This document completes the **I.1** frontend audit, Stitch design-system reconciliation, component inventory, and UI-to-API contract mapping.

- **Preserved active operator workflow:** All existing routes (`/`, `/warehouse`, `/monitor`, `/streams`, `/events`, `/search`, `/assistant`, `/pipelines`, `/settings`) remain untouched in `I.1`.
- **Deferred to I.2+:** Production search job UI (`/search` lifecycle, `useSearchJob` polling/cancellation) is deferred to **I.2** after **F.5** delivers real-footage ranked retrieval. Multi-pane playback/timeline/overlay workstation is deferred to **I.3**. P1 investigations and exports are deferred to **I.4** and remain hidden from navigation until implemented.
- **Stitch reference posture:** Stitch project `projects/7178819928023188603` (*FrameFlux CCTV Search Platform*, 17 screens + `FrameFlux — Design System`) is treated as visual/UX reference only, not executable code or proof of backend capability.

---

## 2. Design System Reconciliation (Stitch vs. Existing App)

### 2.1 Token Mapping (`app/globals.css` → Warehouse Design System)

Existing `app/globals.css` already uses Tailwind v4 (`@import "tailwindcss";`) and dark-first CSS variables (`--ff-*`), which align closely with the Stitch `FrameFlux — Operational Visual Intelligence` specification:

| Role | Existing `app/globals.css` | Stitch Design System | I.1 Target Token |
|---|---|---|---|
| App background | `#090c10` (`--ff-bg`) | `#090B0D` (`app-bg`) | `#090B0D` (`--ff-bg`) |
| Sidebar / rail | `#10151b` (`--ff-surface`) | `#0D1013` (`sidebar`) | `#0D1013` (`--ff-sidebar`) |
| Primary surface | `#10151b` (`--ff-surface`) | `#111519` (`surface`) | `#111519` (`--ff-surface`) |
| Elevated surface | `#151b23` (`--ff-surface-2`) | `#171C21` (`surface-elevated`) | `#171C21` (`--ff-surface-2`) |
| Subtle / primary border | `#252d38` (`--ff-border`) | `#1C232A` / `#252C33` | `#1C232A` / `#252C33` |
| Primary text / secondary / muted | `#f0f4f8` / `#94a3b8` | `#F1F4F6` / `#A0AAB5` / `#687582` | `#F1F4F6` / `#A0AAB5` / `#687582` |
| Primary accent | `#2dd4bf` (`--ff-accent`, teal) | `#43E6A0` (`primary`, emerald-mint) | `#43E6A0` (`--ff-accent`) + `#102B21` (`--ff-accent-surface`) |
| Semantic status | `#60a5fa` / `#34d399` / `#fbbf24` / `#f87171` | `#60A5FA` / `#43E6A0` / `#F5B942` / `#F87171` | Keep semantic tokens; always pair color with text/icon |
| Typography | `Inter` + `.font-mono-telemetry` (`tabular-nums`) | `Inter` + `JetBrains Mono` (`tabular-nums`) | Reuse `Inter` + `JetBrains Mono` (`tabular-nums`) |
| Motion | Tailwind defaults | `100ms` state, `180ms` enter, `120ms` exit | Respect `prefers-reduced-motion`; no decorative pulse |

### 2.2 Voice & Evidence Copy Rules (from Spec §13 & Stitch Design System)

1. Never display arbitrary confidence percentages (e.g., `87% match`) or ML engineering jargon (`embeddings`, `cosine similarity`, `vector distance`) in operator-facing search UI.
2. Distinguish evidence tiers explicitly: `Strong match`, `Possible match`, `Insufficient evidence`, alongside observed facts vs. unverified inferences.
3. Keep CCTV footage in natural color/contrast; use `#43E6A0` bounding boxes only when localization evidence exists (never on scene-level text matches without coordinates).

---

## 3. Existing Frontend Audit & Reusable Assets

### 3.1 Route & File Inventory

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

## 4. Target Component Inventory (`components/warehouse/` & `lib/`)

### 4.1 Stitch Screen-to-Route & Phase Mapping

| Stitch Screen(s) | Target Route | Phase | Notes |
|---|---|---|---|
| `01 — Search Home`, `03 — Advanced Search Refinement` | `/search` | **I.2** | Primary entry; composer, scope chips, coverage summary, recent searches (only if persisted) |
| `02 — Search Results` | `/search?job=<id>` | **I.2 / I.3** | 3-pane results workstation (list + central player/timeline + collapsible evidence panel) |
| `04 — Reference Image Search` | `/search` (attachment drawer/mode) | **I.3 / G.3** | Feature-gated until G.3 reference-image retrieval is validated |
| `05 — Live Camera Monitoring`, `06 — Single Camera Detail` | `/cameras`, `/cameras/[id]` | **I.4** | Reuses monitor logic; live vs. recorded mode distinct; 1-cam pilot before 2×2 grid |
| `11 — Camera Sources`, `12 — Add Camera Wizard` | `/admin/sources` | **I.4** | RTSP wizard, connection test, zone editor with revision history |
| `13 — Storage & Indexing`, `14 — System Health`, `15 — Settings` | `/admin/storage`, `/admin/health`, `/settings` | **I.4** | Real DB/file/coverage stats only; no fabricated charts |
| `10 — Search History` | `/history` | **I.2 / I.4** | Only if search jobs are persisted and authorized |
| `07 — Investigations Overview`, `08 — Investigation Detail`, `09 — Saved Evidence` | `/investigations`, `/investigations/[id]`, `/evidence` | **P1 (I.4)** | Hidden from nav when P1 endpoints are not enabled |
| `16 — Authentication`, `17 — Initial Setup & Onboarding` | `/login`, `/setup` | **J.1 / J.2** | Auth & first-run onboarding |

### 4.2 Proposed Shared Components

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

## 5. Warehouse Workflow & UI/API Contract Mapping

### 5.1 End-to-End Flow: Available Today vs. Blocked on F.1 / F.4 / F.5

| Workflow Step | UI Requirement | Available Today (Verified Endpoints) | Depends on F.1 / F.4 / F.5 / G / J |
|---|---|---|---|
| **1. Query & Scope** | Query text (1–1000 chars), camera multi-select, local/UTC time range, zone filter, resolved-scope chips | `GET /api/v1/sources` (cameras + `config.zones`), `GET /api/v1/sources/{id}/zones` (versioned zones) | **F.1:** `SearchRequest` validation, facility timezone & relative-time resolution (`yesterday`, `morning`, etc.), authorized `source_ids`, clarification reason; **J.1:** principal camera authorization |
| **2. Search Job Lifecycle** | Async submit, stage indicator (`queued` → `planning` → `retrieving` → `grouping` → `verifying` → `completed`), cancel, coverage preflight | `GET /api/v1/sources/{id}/coverage?start=...&end=...` (per-camera recorded/indexed spans & gaps) | **F.4:** `POST /api/v1/search/jobs` (202, idempotency key, 429 cap), `GET /api/v1/search/jobs/{id}` (stage, counts, scoped coverage, `searchable` flag), `POST .../cancel` |
| **3. Ranked Results** | Ordered clip cards with camera, capture timestamp, duration, match status, thumbnail, summary | Legacy `POST /api/v1/search` (`TemporalEvent` only) & `POST /api/v1/warehouse/movements` (SKU-only) — **not suitable for general semantic search** | **F.5:** Ranked, deduplicated clip intervals (`recording_id` / multi-part playlist, `start_at`, `end_at`, `offset_us`, `rank`, `match_status`, `evidence_summary`, `supporting_observation_ids`) |
| **4. Selected Recording & Playback Offset** | Range-capable MP4 playback, seek to `offset_s`, clamp to `duration`, handle multi-segment clips & 410/404 | `GET /api/v1/sources/{id}/playback/resolve?capture_at=...`, `GET /api/v1/recordings/{id}/playback` (200/206 `Accept-Ranges: bytes`), `GET /api/v1/recordings/{id}/frame?offset_us=...` | **F.5:** Multi-segment playlist / split-clip descriptor when a matched interval spans archive files |
| **5. Timeline** | Recorded vs. indexed bands, gaps, match highlight, playhead, click-to-seek | `GET /api/v1/sources/{id}/recordings` (`recordings[]`, `coverage_intervals[]`), `GET /api/v1/sources/{id}/coverage`, `GET /api/v1/sources/{id}/playback/resolve` | **F.4/F.5:** Scoped coverage & match interval bounds aligned to active `index_version` |
| **6. Evidence & Uncertainty** | Observed facts vs. inference, bounding boxes (only if localized), keyframes/crops, gap/clock warnings | `GET /api/v1/recordings/{id}/observations` (`bbox_xyxy`, `offset_us`, `crop_url`, `clock_quality`), `GET /api/v1/observations/{id}/crop` | **F.5:** Grounded observation IDs per clip; **G.2:** VLM `VerificationResult` (`supported`/`possible`/`insufficient`, `observed_facts`, `cited_frame_ids`); **G.3:** Reference-image region search; **I.4:** Investigations/exports |

### 5.2 TypeScript Contract Alignment (`types/contracts.ts` & `lib/api.ts`)

- Existing `types/contracts.ts` covers real-time `PredictionMessage`, `TemporalEventContract`, `StreamHealthContract`, `ZoneConfig`, and `LineConfig`.
- `lib/api.ts` currently types legacy `ApiEvent`, `ApiEvidenceItem`, `ApiSource`, and `SessionDiagnostics`, but has **no types** for `recordings.py` (`/recordings`, `/coverage`, `/playback/resolve`, `/observations`) or future F.1/F.4/F.5 search contracts.
- **I.2 Prerequisite:** Add strict TypeScript interfaces (no `any`) for `RecordingItem`, `CoverageResponse`, `PlaybackResolution`, `VisualObservationItem`, `SearchJobCreateRequest`, `SearchJobResponse`, and `SearchResultClip` generated/mirrored from Pydantic schemas in `backend/app/search/contracts.py`.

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

### 8.2 Unresolved Contract Questions (for F.1 / F.4 / F.5 / G.2 / J.1)

| ID | Question | Target Milestone |
|---|---|---|
| `Q-I1-01` | Will multi-segment search results (spanning >1 `Recording` file) return a `parts[]` playlist array or split into separate result items? | **F.3 / F.5** |
| `Q-I1-02` | What exact `match_status` enum values will F.5 emit before G.2 VLM verification is enabled (`candidate` / `unverified` vs. `possible` / `strong`)? | **F.5 / G.2** |
| `Q-I1-03` | Will F.4 `GET /api/v1/search/jobs/{id}` embed the full `CoverageSummary` per camera inline, or return a summary + link to `/sources/{id}/coverage`? | **F.4** |
| `Q-I1-04` | How will facility timezone (e.g. `Asia/Karachi`) be exposed to the frontend (`GET /api/v1/health/ready` or `GET /api/v1/settings` / search plan response)? | **F.1** |
| `Q-I1-05` | Will `SearchRequest` persist recent searches server-side per principal (for Stitch screen `10 — Search History`), or only in I.2+ once J.1 auth exists? | **F.4 / J.1** |
| `Q-I1-06` | What is the exact frame-sync tolerance (ms) between `VisualObservation.offset_us` and `<video>.currentTime` before hiding stale bounding boxes during playback? | **I.3 / D.4** |
