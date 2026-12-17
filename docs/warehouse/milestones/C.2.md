# Milestone C.2 — Integrate the Validated Local Roboflow Service

Status: PASSED (opt-in adapter integrated; detector benchmark and release approval remain at `C.3`)
Starting `origin/dev` SHA: `26d36d922a731a91c58458e6629031b8131058c1` (PR #1 merge of `work/warehouse-integration-1` at `9068aed46dd0f925000eeba214dda5af270af7c0`)
Work branch: `work/warehouse-c2`
Host environment: Windows, 12th Gen Intel Core i7-1265U (10C/12T), 31.44 GB RAM, no NVIDIA GPU, Docker `29.10.1` / Compose `v5.8.1`, Python `3.12.16`.

---

## 1. Adapter & Configuration Summary

- **Module:** `vision/detection/roboflow.py` (`RoboflowInferenceAdapter(DetectorAdapter)`), exported in `vision/detection/__init__.py` and wired into `create_detector()` in `vision/detection/adapters.py` as an explicit opt-in (`roboflow` / `roboflow:<model_id>` or `extra={"backend": "roboflow"}`).
- **Baseline preservation:** `FRAMEFLUX_DEFAULT_MODEL` remains `"mobilenet-ssd"` and `FRAMEFLUX_DETECTOR_BACKEND` remains `"legacy"` in `backend/app/core/config.py`. Legacy `mobilenet-ssd`, `rfdetr-nano` (`RFDETRNanoAdapter`), and `warehouse-loco` paths are unchanged.
- **Dependency conflict avoidance:** Rather than adding `inference-sdk` (`supervision<0.31.0`, which conflicts with `trackers==2.7.1` / `supervision==0.33.3`), `RoboflowInferenceAdapter` uses `requests==2.34.2` and `pyyaml==6.0.4` already pinned in `requirements.txt` against `GET /info` and `POST /infer/object_detection`.
- **Security & worker boundary:**
  - Enforces loopback-only `http://` URLs (`127.0.0.1`, `localhost`, `::1`), rejects embedded URL credentials, disables HTTP redirects (`allow_redirects=False`), enforces explicit timeouts (`timeout_s`), bounds concurrency via `BoundedSemaphore(max_inflight)` (default `1`), sends optional API keys via `Authorization: Bearer` only, and redacts secret values from error messages.
  - Runs synchronously inside `VisionProcess` (`asyncio.to_thread(engine.process_frame, frame)`), keeping the FastAPI event loop non-blocking.

---

## 2. Coordinate, Preprocessing & Taxonomy Mapping

- **Center-to-`xyxy_px` conversion:** `RoboflowInferenceAdapter._decode_response()` validates finite `x`, `y`, `width`, `height`, `confidence` (`0 <= conf <= 1`), positive `image.width`/`image.height`, scales from `response["image"]` dimensions to `(frame.width, frame.height)`, converts `(cx - w/2, cy - h/2, cx + w/2, cy + h/2)`, and passes boxes through `clip_and_filter_boxes()` (counting zero-area/clipped-empty boxes in `invalid_box_count`).
- **Taxonomy translation:** Resolved `pred["class"]` strings are normalized and mapped via `ml/configs/taxonomy.yaml` (`canonical_classes` `0..9`); non-warehouse COCO classes (e.g., `refrigerator`) map to `(10, "unknown")` per `unknown_label_policy`, while `model_version` preserves server and package provenance (`roboflow-1.10.2:coco/38:5362b72bfb9f`).
- **Alignment check on `tests/fixtures/warehouse/real_cam026_f1218.jpg` (`1920x1080`, SHA-256 `90cbf350b36b3df0ea8b0ce6691229daa6ad93e145ff8b730ab52926c99b801c`):**
  - C.1 center box `(724.0, 280.5, 198.0, 257.0)` decoded to `xyxy_px = [625.0, 152.0, 823.0, 409.0]` (normalized `[0.3255, 0.1407, 0.4286, 0.3787]`), confidence `0.4482`, label `unknown` (`refrigerator`).

---

## 3. Service Startup, Timings & Offline Notes

- **Service image & model:** `roboflow/roboflow-inference-server-cpu:1.10.2@sha256:e39d2f1bc5d155a63cf1f4cdd7d2a201b11276bbe7ddc88510c9d861bc708684` (Compose project `frameflux-c2`, loopback `127.0.0.1:9002:9001`), model `rfdetr-nano` -> `coco/38` (`model_package_id: 5362b72bfb9f`).
- **Startup timings:**
  - Cold container startup (`/info` ready): `26,947 ms`.
  - Cached container restart (`/info` ready): `13,456 ms`.
- **Inference timings (`real_cam026_f1218.jpg`, `1920x1080`):**
  - Cold first call (weight download + ONNX init): `24,021.545 ms` adapter total, `354.795 ms` server-reported `time`.
  - Warm smoke (`5` consecutive calls):
    - **Adapter total (ms):** `[307.483, 334.473, 332.117, 326.135, 376.116]` — `mean = 335.265 ms`, `p50 = 332.117 ms`.
    - **Server-reported `time` (ms):** `[284.679, 296.927, 304.739, 301.079, 338.850]` — `mean = 305.255 ms`, `p50 = 301.079 ms`.
    - **Adapter encode/HTTP/decode overhead:** `~30.0 ms` (`~3.0 FPS` single-stream CPU provisional throughput).
- **Offline cache observation:** Restarting with `ROBOFLOW_OFFLINE_MODE=True` and calling `POST /infer/object_detection` directly failed (`HTTP 500`, `No offline-weights record found for model 'coco/38'`) when the offline-weights index had not been materialized; live container integration tests ran against `ROBOFLOW_OFFLINE_MODE=False` with the local cache volume.

---

## 4. Verification Results

| Check | Command | Exit | Result |
|---|---|---|---|
| Vision & Adapter Suite (with live Roboflow `9002`) | `FRAMEFLUX_ROBOFLOW_TEST_ENDPOINT=http://127.0.0.1:9002 ..\frameflux\.venv\Scripts\python.exe -m pytest vision/tests/ -v` | `0` | **`35 passed in 13.07s`** (10 contract tests, 1 live `VisionEngine` + `SessionTracker` test, all legacy `mobilenet-ssd` / `warehouse-loco` / temporal / eval tests) |
| Lint (`ruff`) | `..\frameflux\.venv\Scripts\ruff.exe check vision/detection/roboflow.py vision/detection/adapters.py vision/detection/__init__.py vision/tests/test_roboflow_adapter.py backend/app/core/config.py` | `0` | All checks passed |
| Git diff check | `git diff --check` | `0` | Clean |

---

## 5. Known Limitations & Next Step (`C.3`)

- **Warehouse class gap:** `rfdetr-nano` (`coco/38`) only emits COCO 80 classes and does not detect `forklift` or `pallet`.
- **Provisional CPU cost:** `~335 ms`/frame on i7-1265U CPU (`~3.0 FPS` single-stream).
- **Next:** **C.3** will benchmark `mobilenet-ssd`, `warehouse-loco` (benchmark-only `AGPL-3.0`), and Roboflow candidates on frozen annotated warehouse splits (`ML.4`/`OP.3`) and make the default detector selection.
