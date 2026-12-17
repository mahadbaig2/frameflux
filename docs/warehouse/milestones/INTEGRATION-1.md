# Integration Candidate 1 — `B.2` + `C.1` + `E.1` (`work/warehouse-integration-1`)

Status: **PASSED (Ready for `dev` review; `B.3`, `C.2`, `E.3` next)**
Base `origin/dev` SHA: `2b453ca64b1c1bf004f244ad31cc096401257320`
Integration Branch: `work/warehouse-integration-1`

## 1. Integrated Commits (Zero Conflicts)

| Track | Source Branch | Reviewed Input SHA | Cherry-Pick Commit | Notes |
|---|---|---|---|---|
| `B.2` | `origin/work/warehouse-b2` | `1b19f8a4ff935a68a156f707e9b27c8167a7a7ec` | `bc3eb27` | RTSP `FrameSource`, isolated lifecycle, admission policy, publisher fixes |
| `C.1` | `origin/work/warehouse-c1` | `fffbf97c259df7a2df6b9aaff178d474b1de729e` | `dc8a1c7` | Isolated Roboflow Inference Service (`rfdetr-nano` / `coco/38`) spike |
| `E.1` | `origin/work/warehouse-e1` | `743c3467309161085d61c21de79f937ec0921b35` | `66ecd1a` | Local dual-encoder (`OpenCLIPEncoder` / `SigLIPEncoder`) spike |

## 2. Review Findings Closed

- **B.2:** Confirmed `connection-test` and `/rtsp/{start,stop,status}` enforce `RtspAdmissionPolicy`, `redact_rtsp_url()`, and `sanitize_error()` within the local dev boundary while `J.1` RBAC is pending; `_run_loop` rechecks `validate_rtsp_target()` and `resolve_secret_ref()` on every reconnect; `delete_source` and app shutdown retain cancellation and cleanup.
- **C.1:** Added explicit **CC BY 4.0** attribution (`NVIDIA PhysicalAI-SmartSpaces`) and source-frame provenance (`Warehouse_026/Camera_0000.mp4`, revision `d38193be60906679124732a4be9a6516821e2bed`, frame `1218` at `40.6 s`) for `tests/fixtures/warehouse/real_cam026_f1218.jpg` in `docs/warehouse/milestones/C.1.md` and `ml/datasets/manifests/sources.yaml`. Scoped the prior offline result precisely to the tested DNS/blackhole-proxy configuration (`--dns 127.0.0.1`, `HTTP_PROXY`/`HTTPS_PROXY=http://127.0.0.1:9`); `rfdetr-nano` remains an opt-in service candidate with no `forklift`/`pallet` classes.
- **E.1:** Pinned exact Hugging Face revisions in `backend/app/memory/semantic_encoder.py` (`1a25a446712ba5ee05982a381eed697ef9b435cf` for `OpenCLIPEncoder`, `7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed` for `SigLIPEncoder`) and enforced pre-load SHA-256 verification (`ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6` and `2c63cb7d1f2e95ba501893cbb8faeb4ea9a3af295498d35097126228659c2af8`) before model instantiation. Retained 512-dim OpenCLIP as the provisional dev choice and kept `ff-spatial-hsv-v1` (64-dim) isolated. Provisioned `public/demo.mp4` and verified `test_memory_and_search.py` passes.
- **Tracker (`docs/warehouse/tracker.yaml`):** Recorded `B.2`, `C.1`, `E.1` (`passed` with scope/limits), `ML.7` (`passed` exploratory), `ML.8` (`skipped_conditional`), `OP.2` (`in_progress` for remaining `B.3–B.4` dataset/archive work), `ML.4`/`OP.3` (`in_progress`, detector release not approved), and `E.2` (`not_started`, blocked on `D.4`/`B.5`).

## 3. Validation Results

| Check | Command / Scope | Exit | Outcome |
|---|---|---|---|
| Env & Registry | `pip check`, `fetch_assets.py`, `benchmarks.warehouse_assets --model --real`, `scripts/validate_warehouse_registry.py`, `ruff check` | `0` | All passed (`sources=6`, `fixtures=4`, `queries=10`, `tracker=84`, `0` cycles) |
| Core Python Suite | `pytest -v` (disposable SQLite DB, provisioned `demo.mp4` + warehouse assets) | `0` | **`61 passed, 2 skipped`** (`test_memory_and_search.py` passed; only Torch `test_real_encoder_smoke_and_invariants` skipped in core venv) |
| MediaMTX RTSP API Flow | `backend.app.main:app` (`8145`) + `frameflux-int1` MediaMTX + pre-provisioned `frameflux-ffmpeg:test` | `0` | Source `189c9c9d-...` `running` (`epoch1=3857f129-...`), duplicate `/rtsp/start` returned `409`, publisher kill -> `reconnecting`, restart -> `running` (`epoch2=7e7acb2a-...`, `reconnect_count=1`, `reconnect_s=9.969`), `/rtsp/stop` -> `stopped`. Saved `.models/warehouse/int1_rtsp_timeline.json` (gitignored). |
| SKU47 Replay | `python -m benchmarks.warehouse_workflow --api http://127.0.0.1:8145 --video .models/warehouse/aisle-close.mp4 --output .models/warehouse/int1_workflow.json` | `0` | `55` predictions, `track_id="2"`, simulated `SKU47` scan, duplicate import, `SKU48` no-match, HTTP `206` Range verified. |
| `C.1` Roboflow Smoke | `roboflow-inference-server-cpu:1.10.2` (`9011`, `OFFLINE_MODE=True`, `frameflux-c1_roboflow_cache`) + `smoke_roboflow.py` | `0` | Resolved `coco/38`, `563.579 ms` server time, `1` detection (`refrigerator`, `0.4524`, `class_id=82`). |
| `E.1` Offline Encoder Smoke | `frameflux-e1-encoder:py312-cpu` (`--network none`, `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`) `pytest backend/tests/test_semantic_encoder.py -v` | `0` | **`11 passed in 58.02s`** (both OpenCLIP 512-dim and SigLIP 768-dim passed pre-load SHA-256 verification and L2/metadata checks). |
| Physical Camera / LiveKit | — | Unrun | Left unrun in this integration checkpoint. |

## 4. Open Items & Next Permitted Steps

- **Next implementation tracks:** **B.3** (independent archive segment recorder + `BigInteger` migration), **C.2** (`RoboflowInferenceAdapter`), and **E.3** (native `pgvector` schema & exact cosine retrieval).
- **Open gates:** `J.1` RBAC/auth before LAN exposure; `K.1` held-out test split (`0` independent real cameras currently).
