# Milestone VL.1.2 — Qwen3-VL 2B Colab Smoke Evidence

Status: **PARTIAL (GPU runtime, SHA-256 fixture, ordered sampling, and inference timing verified; Pydantic `VL1SmokeObservation` validation failed due to `max_new_tokens=256` JSON truncation)**  
Notebook: [`ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb`](../../../ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb) (commit `b77db621a9284e24a8134b21ec6494f10fa55376` / `fefcacdcac4c8d25fe911b92482a02b054307e45`)  
Evidence JSON: [`reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json`](../../../reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json)

## 1. Acceptance Criteria Audit (against `VL.1.2-colab-smoke.md`)

| Criterion | Expected | Observed in Evidence | Status |
|---|---|---|---|
| **Checkpoint & Revision** | `Qwen/Qwen3-VL-2B-Instruct`, `89644892e4d8`, `Apache-2.0`, `pytorch_transformers` | `Qwen/Qwen3-VL-2B-Instruct`, `89644892e4d8`, `Apache-2.0`, `pytorch_transformers` | **PASS** |
| **GPU & Environment (Cell 1b)** | CUDA GPU (`T4` or `L4`), `transformers>=4.57.0`, `qwen-vl-utils>=0.0.14`, `av>=12.0.0`, `pydantic>=2.0` | `NVIDIA L4` (`22.03` GB VRAM), `235.44` GB free disk, Python `3.13.18`, `torch 2.14.1+cu130` (CUDA `13.0`), `transformers 5.24.1`, `av 19.1.0`, `qwen_vl_utils 0.0.14`, `pydantic 2.14.4` | **PASS** |
| **Approved Fixture & SHA-256 (Cell 2)** | `aisle-close.mp4` (`taltech-aisle-close-crop`), SHA-256 `373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430` | Exact match; `sha256_verified: true` | **PASS** |
| **Ordered Frame Sampling (Cell 3a)** | Up to `6` ordered frames within `500,000` px budget, monotonic `pts_us` | `num_frames: 6`, `pts_us_ordered: [0, 2375000, 4750000, 7166666, 9541666, 11958333]`, `monotonic_pts_verified: true` | **PASS** |
| **Timing & VRAM (Cell 3b)** | Record `model_load_s`, `inference_latency_s`, `peak_vram_mb` | `model_load_s: 32.785`, `inference_latency_s: 14.46`, `peak_vram_mb: 4187.54` | **PASS** |
| **Pydantic Schema Validation (Cell 3b)** | `schema_valid: true` with parsed `VL1SmokeObservation` | `schema_valid: false`, `parsed_output: null`, `validation_error: json_invalid` (EOF at line 22 col 38) | **FAIL** |
| **Compact JSON Export (Cell 4)** | `vl1_qwen3_vl_2b_smoke_evidence.json` exported cleanly | Exported with all expected keys (`milestone`, `frameflux_commit`, `model_id`, `model_revision`, `environment`, `fixture`, `sampling`, `metrics`, `schema_valid`, `parsed_output`, `raw_output`, `validation_error`) | **PASS** |

## 2. Root Cause of Schema Validation Failure

In `ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb` Cell 3b, `model.generate(**inputs, max_new_tokens=256, do_sample=False)` capped generation at `256` tokens. The model produced valid-looking JSON inside a ```` ```json ```` fence (`summary`, `observed_classes`, `temporal_order_verified: true`, and 3 complete `events` entries), then hit the 256-token ceiling mid-string on the 4th event (`"event_type": "object_stationary`).

## 3. Closure Requirement

- Re-run `ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb` in Colab with `max_new_tokens >= 512` (e.g., `512` or `768`) and confirm `schema_valid: true` before marking `VL.1.2` as `passed`.
