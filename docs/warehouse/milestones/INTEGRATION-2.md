# Integration Candidate 2 — `B.3` + `C.2` + `E.3` (`work/warehouse-integration-2`)

Status: **PASSED (Ready for `dev` review; `B.4`, `C.3`, `E.2` next)**
Base `origin/dev` SHA: `26d36d922a731a91c58458e6629031b8131058c1`
Integration Branch: `work/warehouse-integration-2`

## 1. Integrated Commits & Conflict Resolution

| Track | Source Branch | Reviewed Input SHA | Cherry-Pick Commit | Conflicts & Resolution |
|---|---|---|---|---|
| `B.3` | `origin/work/warehouse-b3` | `25645e66ccea06c53f97a25716e25b720970ac17` | `4a44502` | None |
| `C.2` | `origin/work/warehouse-c2` | `ef438f2ba7fbddab50babcb30635322e363a4388` | `f381840` | Clean auto-merge on `backend/app/core/config.py` |
| `E.3` | `origin/work/warehouse-e3` | `e36c3b6ffc766965007dd74404c3be28639109a7` | `ea03dca` | Resolved `backend/app/database/__init__.py` & `models.py` by preserving both `Recording`/`CoverageInterval` (`B.3`) and `EmbeddingModelRecord`/`VisualVectorV1` (`E.3`) |

## 2. Migration Graph Reconciliation (`alembic`)

- `B.3` (`f3a9c1b2d4e5`) and `E.3` (`e3f1a9c2b401`) both descend from `d182a20f91c4` and modify disjoint tables/columns.
- Added additive merge revision `a5f131caadad_merge_b_3_archive_and_e_3_pgvector_heads.py` (`f3a9c1b2d4e5, e3f1a9c2b401 -> a5f131caadad (head)`).
- Fixed `b067e3fd77c2_session_media.py` (`Base.metadata.create_all`) to execute `CREATE EXTENSION IF NOT EXISTS vector` on PostgreSQL before `create_all`, unblocking fresh PostgreSQL `upgrade head`.
- **All 8 starting-state upgrades reached `a5f131caadad (head)`:**
  - SQLite: `fresh`, `d182a20f91c4` (seeded), `f3a9c1b2d4e5`, `e3f1a9c2b401` (all `0`).
  - PostgreSQL `17.12` (`pgvector 1.0.0`): `fresh`, `d182a20f91c4` (seeded `src-d182` preserved), `f3a9c1b2d4e5`, `e3f1a9c2b401` (all `0`).
- **PostgreSQL combined data check:** Inserted and read `TemporalEvent` with `5,000,000,000` us (`> 2^31 - 1`), `Recording` (`60,000,000` us), and `CoverageInterval` (`recorded`).

## 3. C.2 Detector Selection & B.3 Archive Recording (Live API `8155`)

- **Reconciled `FRAMEFLUX_DETECTOR_BACKEND` wiring:** `sessions.py:start_session`, `worker.py:SessionManager.start_session`, and `vision/engine/pipeline.py:VisionEngine.from_model_id` now propagate `settings.detector_backend` (`roboflow`) and `settings.roboflow_*` (`endpoint`, `model_id`, `timeout_s`, `api_key_env`) into `ModelSpecification.extra` when no explicit `model_id` overrides it.
- **API detector-selection verification:**
  - With `FRAMEFLUX_DETECTOR_BACKEND=roboflow` and `FRAMEFLUX_ROBOFLOW_ENDPOINT=http://127.0.0.1:9012`, `POST /api/v1/sources/{demo_id}/sessions` (no `model_id` passed) returned `model_id: "roboflow:rfdetr-nano"`, `model_version: "roboflow-1.10.2:rfdetr-nano"`, and `POST /frame?mode=sync&t=1.0` on `real_cam026_f1218.jpg` returned `model_version: "roboflow-1.10.2:coco/38:5362b72bfb9f"` (`183.36 ms`).
  - Explicit `{"model_id": "mobilenet-ssd"}` still ran `caffe-52eed8be8052`.
  - Stopping `frameflux-int2-roboflow` caused `/frame?mode=sync` to return `HTTP 500` without interrupting the active B.3 archive recorder.
- **B.3 Archive Recording (`segment_seconds=3`, `warehouse-test`):**
  - Finalized segments continued arriving during the Roboflow outage; killing Publisher 1 produced `2` explicit `status="gap"` `CoverageInterval` rows; restarting pre-provisioned Publisher 2 produced a new `epoch_id` (`855d0548-...` vs `8acfb1ee-...`, `reconnect_count=1`); `4` finalized segments decoded with PyAV and matched `Recording.sha256` before clean `/recording/stop`.

## 4. E.3 PostgreSQL `pgvector` Verification

- `scripts/verify_e3_pgvector.py --fixture tests/fixtures/warehouse/e3_openclip_sample.json` against combined PostgreSQL `17.12` (`pgvector 1.0.0`, `a5f131caadad`): **`200` rows**, `p50=4.393 ms`, `p95=6.354 ms`, `populated_downgrade_upgrade_passed=true` (`E3_PG_VERIFY_EXIT:0`).
- Deferred FKs (`observation_id`, `segment_id`, `recording_id`) and `J.1` authorization remain tracked in `B.4`/`D.4`/`E.2`/`J.1`.

## 5. Registry, Lint, Full `pytest`, and SKU47 Replay

- `scripts/validate_warehouse_registry.py`, `ruff check`, `pytest -q`, and `benchmarks.warehouse_workflow` (`WORKFLOW_EXIT:0`: `55` predictions, `track_id="2"`, simulated `SKU47` scan, duplicate CSV import, `SKU48` no-match, HTTP `206` Range) executed and recorded below.
- `OP.2` remains `in_progress` for remaining `B.4` timestamp/dataset roundtrip; `B.4`, `C.3`, and `E.2` remain `not_started`.
