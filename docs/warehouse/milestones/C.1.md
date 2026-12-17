# Milestone C.1 — Isolated Roboflow Inference Service Spike

Status: PASSED (compatibility spike; full detector benchmark and release approval remain at `C.3`)
Baseline commit: `2b453ca64b1c1bf004f244ad31cc096401257320` (`work/warehouse-c1`)
Host environment: Windows, 12th Gen Intel Core i7-1265U (10C/12T), 31.44 GB RAM, no NVIDIA GPU, Docker `29.10.1` / Compose `v5.8.1`, isolated Python `3.12` client venv (`.venv-roboflow`).

---

## 1. Runtime & Candidate Selection

- **Runtime image:** `roboflow/roboflow-inference-server-cpu:1.10.2@sha256:e39d2f1bc5d155a63cf1f4cdd7d2a201b11276bbe7ddc88510c9d861bc708684` (`amd64/linux`, ~9.55 GiB).
- **Client SDK isolation:** `inference-sdk==1.10.2` requires `supervision<0.31.0`, which conflicts with `trackers==2.7.1` (`supervision>=0.31.0`) in `requirements.txt`. `inference-sdk==1.10.2` is pinned separately in `requirements-roboflow.txt` and installed in `.venv-roboflow` (gitignored).
- **Selected spike model:** `rfdetr-nano` (resolves to `coco/38`, `model_package_id: 5362b72bfb9f01d2e0b8cba2048d932c`, `backend: onnx`, `quantization: fp32`, `384x384` model input).
  - **Cached weights (`weights.onnx`):** SHA-256 `479d018567c73d71db16690379d68567b0a70428769020a05481ef96fb595f8d` (MD5 `7ce512d5e0a19409b0aab081edddca1f`), stored under `/tmp/cache/shared-blobs/`.
  - **License:** Runtime core (`roboflow/inference` core) is **Apache-2.0**; RF-DETR Nano weights (`roboflow/rf-detr`) are **Apache-2.0** (commercial self-hosting permitted).
  - **Class coverage:** `class_names.txt` contains 80 COCO classes (`person`, `truck`, `car`, etc.) with sparse COCO indices (e.g., `class_id: 82` for `refrigerator`). **It does not include `forklift` or `pallet`.**
- **Rejected / quarantined candidates:**
  - `rfdetr[plus]` (`Atto`, `Femto`, `Pico`, `XL`, `2XL`): **Rejected** for permissive baseline due to Roboflow Platform Model License 1.0.
  - `warehouse-loco` (`loco.onnx`): **Quarantined** as benchmark-only (`AGPL-3.0`); `mobilenet-ssd` (`MIT`) remains the active CPU baseline.
- Recorded in `ml/datasets/manifests/sources.yaml` under `c1_roboflow_candidates`.

---

## 2. Service Contract & Security Configuration

- **Compose definition:** `infrastructure/roboflow/docker-compose.yml` (`-p frameflux-c1`), binding loopback only (`127.0.0.1:9001:9001`), resource-limited (`cpus: 4.0`, `mem_limit: 4g`), named volume `roboflow_cache:/tmp/cache`, with `ALLOW_CUSTOM_PYTHON_EXECUTION_IN_WORKFLOWS=False` and `WORKFLOWS_ENABLED=False`.
- **OpenAPI verification (`/openapi.json`):**
  - Server reports `Roboflow Inference Server`, version `1.10.2`.
  - Readiness endpoint: `GET /info` (HTTP `200`, `{"name": "Roboflow Inference Server", "version": "1.10.2", ...}`).
  - Registry endpoint: `GET /model/registry` (reports `model_id: "coco/38"`, `input_height: 384`, `input_width: 384`, `task_type: "object-detection"`).
  - Detection endpoint: `POST /infer/object_detection` (`ObjectDetectionInferenceRequest` -> `ObjectDetectionInferenceResponse`).
- **Client hardening (`scripts/warehouse/smoke_roboflow.py`):**
  - Enforces loopback-only `http://` URLs (`127.0.0.1`, `localhost`, `::1`), rejects embedded URL credentials, disables HTTP redirects (`follow_redirects=False`), disables active learning (`disable_active_learning=True`), sends optional `ROBOFLOW_API_KEY` via `Authorization: Bearer` (`api_key_transport="header"`), and redacts sensitive fields/tokens from logs and JSON outputs.
  - Public `rfdetr-nano` (`coco/38`) ran without requiring a `ROBOFLOW_API_KEY`.

---

## 3. Smoke Runs, Timing & Failure Evidence

### 3.1 Fixtures & Commands

| Run | Command | Exit | Outcome / Notes |
|---|---|---|---|
| Compose validate | `docker compose -p frameflux-c1 -f infrastructure/roboflow/docker-compose.yml config --quiet` | `0` | Valid isolated config |
| Positive smoke (warm) | `.venv-roboflow\Scripts\python.exe scripts/warehouse/smoke_roboflow.py --image tests/fixtures/warehouse/real_cam026_f1218.jpg --model-id rfdetr-nano --confidence 0.25 --warmup 2 --repeat 5 --timeout 30 --output .models/warehouse/c1_smoke_positive.json` | `0` | 1 detection (`refrigerator`, `0.4524`); 0 `forklift`/`pallet` |
| Empty-scene smoke | `.venv-roboflow\Scripts\python.exe scripts/warehouse/smoke_roboflow.py --image tests/fixtures/warehouse/synthetic_marker_f0.jpg --model-id rfdetr-nano --confidence 0.25 --timeout 30 --output .models/warehouse/c1_smoke_empty.json` | `0` | `predictions: []` (`prediction_count: 0`) |
| Missing/unknown model | `.venv-roboflow\Scripts\python.exe scripts/warehouse/smoke_roboflow.py --image tests/fixtures/warehouse/real_cam026_f1218.jpg --model-id nonexistent-model/999 --timeout 10` | `1` | HTTP `404` from `/model/add` ("Requested Roboflow resource not found") |
| Timeout enforcement | `.venv-roboflow\Scripts\python.exe scripts/warehouse/smoke_roboflow.py --image tests/fixtures/warehouse/real_cam026_f1218.jpg --model-id rfdetr-nano --timeout 0.01` | `1` | `ERROR: Inference request exceeded timeout of 0.01s` |
| External URL rejected | `.venv-roboflow\Scripts\python.exe scripts/warehouse/smoke_roboflow.py --image tests/fixtures/warehouse/real_cam026_f1218.jpg --endpoint https://detect.roboflow.com --model-id rfdetr-nano` | `2` | `ERROR: Endpoint must use http:// for local loopback, got 'https'` |

### 3.2 Smoke Timing & Resource Measurements (Labeled Smoke Measurement)

- **Cold container startup (`/info` ready):** `22,693 ms` (`22.69 s`).
- **First request (weight download + ONNX session init + inference):** `28,255.82 ms` HTTP RTT (`671.45 ms` server-reported `time`).
- **Warm smoke (`real_cam026_f1218.jpg`, `1920x1080`, SHA-256 `90cbf350b36b3df0ea8b0ce6691229daa6ad93e145ff8b730ab52926c99b801c`, `warmup=2`, `repeat=5`):**
  - **Provenance & Attribution:** Extracted from `smartspaces-warehouse-026-cam0` (`MTMC_Tracking_2026/test/Warehouse_026/videos/Camera_0000.mp4`, Hugging Face revision `d38193be60906679124732a4be9a6516821e2bed`), frame `1218` (`40.6 s` at `30 FPS`). Attribution: NVIDIA PhysicalAI-SmartSpaces (**CC BY 4.0**).
  - **HTTP round-trip (ms):** `p50 = 587.835`, `p95 = 866.755`, `mean = 610.173` (samples: `381.279, 587.835, 605.663, 544.06, 932.028`).
  - **Server-reported `time` (ms):** `p50 = 547.887`, `p95 = 769.417`, `mean = 553.347` (samples: `339.516, 547.887, 557.146, 499.703, 822.485`).
- **Container memory (`docker stats --no-stream`):** `1.498 GiB / 4 GiB` (`37.45%`), `37` PIDs.

### 3.3 Sanitized Positive Response Example

```json
{
  "inference_id": "d002536c-4811-48af-9787-6d80ff8e3b01",
  "time": 0.8224845969998569,
  "resolved_model": {
    "model_id": "coco/38",
    "model_package_id": "5362b72bfb9f01d2e0b8cba2048d932c",
    "backend": "onnx",
    "quantization": "fp32"
  },
  "image": {
    "width": 1920,
    "height": 1080
  },
  "predictions": [
    {
      "x": 724.0,
      "y": 280.5,
      "width": 198.0,
      "height": 257.0,
      "confidence": 0.45239511132240295,
      "class": "refrigerator",
      "class_id": 82,
      "detection_id": "f98d82ac-d2dc-4fbe-a714-947260aa25fb"
    }
  ]
}
```

### 3.4 Artifact Hashes (Gitignored Outputs)

- `.models/warehouse/c1_smoke_positive.json`: `F85BEBF211B3447185D1AE45DEAC5DEDE6D6CB02BA35C5EC71589694590E117C`
- `.models/warehouse/c1_smoke_empty.json`: `729B8ED2F4A95B370DF8578346E1116E36FABAB97E7B32DFB5CE1D7FC99CA25B`
- `.models/warehouse/c1_smoke_offline.json`: `FF0FE147A94DA7DF5E995A2927758608064D421A523E20D34460559AB140AB1F`

---

## 4. Offline Behavior Verification

Cached restart was tested by restarting the container with `--dns 127.0.0.1` and blackhole proxy env (`HTTP_PROXY=http://127.0.0.1:9`, `HTTPS_PROXY=http://127.0.0.1:9`, `NO_PROXY=127.0.0.1,localhost`) while preserving `127.0.0.1:9001:9001` and the cached `frameflux-c1_roboflow_cache` volume:
1. **Outbound check (`docker exec ... requests.get('https://api.roboflow.com', timeout=3)`):** Failed with `ProxyError` / `ConnectionRefusedError` (`exit 1`), confirming outbound access was blocked under the tested DNS/proxy configuration.
2. **Default restart (`OFFLINE_MODE=False`):** Failed (`HTTP 500`, `exit 1`) because `inference_models.weights_providers.roboflow.get_model_metadata` calls `api.roboflow.com` before checking `/tmp/cache`.
3. **Offline restart without warmup (`OFFLINE_MODE=True`):** Failed (`HTTP 500`, `exit 1`): `No offline-weights record found for model 'coco/38'. Build the offline cache by running once with network access and OFFLINE_MODE_WARM_UP=True, then restart with OFFLINE_MODE=True.`
4. **Provisioned offline workflow (`OFFLINE_MODE_WARM_UP=True` online -> `OFFLINE_MODE=True` offline):** **Passed (`exit 0`)** under the tested DNS/proxy configuration (`304.871 ms` server time, `8025.256 ms` first-load HTTP RTT). A stronger container egress-isolation claim (e.g., `--network none` or internal-only Docker network) requires a corresponding test.

---

## 5. C.2 Handoff & Preprocessing / Coordinate Contract

C.2 (`RoboflowInferenceAdapter(DetectorAdapter)`) must account for these observed service facts:
1. **Coordinates:** Predictions use **center-based pixel coordinates** (`x`, `y`, `width`, `height`) in the image dimensions reported by `response["image"]`. Convert to `xyxy_px` via `[x - width / 2, y - height / 2, x + width / 2, y + height / 2]` and pass through `clip_and_filter_boxes(..., frame.width, frame.height)`.
2. **Client downsizing:** `InferenceConfiguration.client_downsizing_disabled` defaults to `True` in `inference-sdk==1.10.2`, so `1920x1080` frames are sent at full resolution and `response["image"]` reports `1920x1080` while the server internally resizes to `384x384` and scales boxes back. Keep `client_downsizing_disabled=True` (or explicitly scale if ever enabled) to avoid double-unletterboxing.
3. **Class IDs & taxonomy:** `coco/38` returns sparse COCO `class_id` values (e.g., `82`) and string `class` names; resolve labels via `pred["class"]` and map through `ml/configs/taxonomy.yaml` (`unknown` policy for non-warehouse classes).
4. **Process & dependency isolation:** Run HTTP calls inside `VisionProcess` (bounded worker/timeout, `max_concurrent_requests=1`), not the FastAPI event loop; keep `inference-sdk` isolated or use direct `httpx` against `POST /infer/object_detection` in the core `.venv` if avoiding `supervision<0.31.0` conflicts.

---

## 6. Contribution to ML.4 & OP.3

- **ML.4:** Establishes the `rfdetr-nano` (`coco/38`) service baseline contract, Apache-2.0 licensing, COCO-only class gap (no `forklift`/`pallet`), and `~548 ms` p50 CPU server latency (`1920x1080` input). Full COCO/warehouse evaluation remains at `C.3`.
- **OP.3:** Documents exact image digest, `model_package_id`, `weights.onnx` SHA-256, and the mandatory `OFFLINE_MODE_WARM_UP=True` -> `OFFLINE_MODE=True` provisioning protocol. Shared `docs/warehouse/tracker.yaml` is left unchanged for the integration step.
