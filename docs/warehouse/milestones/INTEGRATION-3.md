# Integration Candidate 3 — `B.4` + `C.3` (`work/warehouse-integration-3`)

Status: **PASSED (Ready for `dev` merge; `B.5` and `D.1` next)**
Base `origin/dev` SHA: `ab2f26c843e2633540094561582dea7509ef43eb`
Integration Branch: `work/warehouse-integration-3`

## 1. Integrated Commits (Zero Conflicts)

| Track | Source Branch | Reviewed Input SHA | Cherry-Pick Commit | Notes |
|---|---|---|---|---|
| `B.4` | `origin/work/warehouse-b4` | `30106b5c3cf1e99e95e88bc26e8105f23e680238` | `6f9b1c9` | Rational PTS/UTC mapping, distinct coverage union, range playback & frame seek |
| `C.3` | `origin/work/warehouse-c3` | `405cc4c4a7ed11b4d40c5ab98387b628b950e5c9` | `a7f8399` | Scoped 3-candidate detector benchmark (`mobilenet-ssd` retained, `roboflow:rfdetr-nano` opt-in, `ML.5` deferred) |

## 2. Validation Results

| Check | Command / Scope | Exit | Outcome |
|---|---|---|---|
| Registry & Lint | `scripts/validate_warehouse_registry.py` + `ruff check vision/ backend/ benchmarks/ scripts/` | `0` | All passed (`sources=6`, `fixtures=4`, `queries=10`, `tracker=84`, `0` cycles) |
| B.4 Playback & Coverage | `pytest backend/tests/test_b4_playback.py -v` (disposable SQLite DB) | `0` | **`3 passed in 7.31s`** (`rational PTS`, `64-bit capture roundtrip`, `distinct recorded vs indexed coverage`, `206/416/409/410/404` playback & marker seek) |
| Combined Python Suite | `pytest -q` (disposable SQLite DB, provisioned assets) | `0` | **`80 passed, 4 skipped`** in `77.63s` |
| Direct Browser Archive Playback & Seek | Playwright Chrome against `127.0.0.1:8165/api/v1/recordings/{id}/playback` (`timestamp_marker.mp4`, `capture_at=2026-12-18T00:00:04.500000Z` -> `offset_us=4500000`) | `0` | Loaded `duration: 10`, sought to `4.5s`, played to `currentTime: 4.758`, rendered `640x360` with `centerRgb: [29, 60, 220]` (**`blue` marker** for `4.0–6.0s`) |
| C.3 Benchmark Smoke | `python -m benchmarks.warehouse_detector_compare --roboflow-endpoint http://127.0.0.1:9003 --warmup 1 --count 2 --out .models/warehouse/int3_c3_smoke.json` (with `frameflux-int3-roboflow` `OFFLINE_MODE=True`) | `0` | All 3 candidates ran cleanly: `mobilenet-ssd` (`detector p50=100.28ms`), `warehouse-loco` (`p50=92.56ms`), `roboflow:rfdetr-nano` (`p50=230.39ms`, server `190.04ms`) |

## 3. Scope, Tracker & Remaining Work

- **B.4:** Marked `passed` for synthetic/API scope and direct archive route browser seek; `J.1` authorization remains pending before multi-user exposure.
- **C.3 & ML.4 / ML.5:** `C.3` and `ML.4` marked `passed` as a scoped `dev`/`val` reference-set benchmark with incumbent `mobilenet-ssd` (`MIT`) retained and `roboflow:rfdetr-nano` (`Apache-2.0`) kept opt-in (`0` held-out `test` recordings exist; no pilot accuracy claim is made). `ML.5` is `blocked` (deferred) pending `>= 1k–3k` approved warehouse images and a frozen held-out split.
- **OP.2 & OP.3 (`in_progress`):** `OP.2` has `B.1` provenance and `B.4` segment lineage (`source_id`, `epoch_id`, `sha256`, `origin_pts_us`, `clock_quality`) complete, while full DVC/FiftyOne/CVAT dataset roundtrip remains due. `OP.3` has fail-closed SHA-256 weight checks and `mobilenet-ssd` rollback complete, while immutable MLflow approval for a fine-tuned warehouse detector awaits `ML.5`.
