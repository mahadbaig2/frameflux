# Milestone VL.1.2 — Qwen3-VL 2B Colab Smoke Evidence (Wave 5 Audit)

Status: **PARTIAL / OPEN (GPU load, SHA-256 fixture, ordered sampling, completed inference, and JSON parse verified; `approximate_frame_indices` contains out-of-range indices `6, 7, 8` for `6` sampled frames `0..5`, and provenance/generation settings were not recorded in the uploaded JSON)**
Notebook: [`ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb`](../../../ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb)
Evidence JSON: [`reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json`](../../../reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json)
Validator & Tests: [`vision/contracts/vl1_smoke.py`](../../../vision/contracts/vl1_smoke.py), [`vision/tests/test_vl1_smoke.py`](../../../vision/tests/test_vl1_smoke.py)

## 1. Acceptance Criteria Audit (against `VL.1.2-colab-smoke.md`)

| Criterion | Expected | Observed in Wave 5 Evidence | Status |
|---|---|---|---|
| **Checkpoint & Revision** | `Qwen/Qwen3-VL-2B-Instruct`, `89644892e4d8`, `Apache-2.0`, `pytorch_transformers` | `Qwen/Qwen3-VL-2B-Instruct`, `89644892e4d8`, `Apache-2.0`, `pytorch_transformers` | **PASS** |
| **GPU & Environment (Cell 1b)** | CUDA GPU (`T4` or `L4`), `transformers>=4.57.0`, `qwen-vl-utils>=0.0.14`, `av>=12.0.0`, `pydantic>=2.0` | `NVIDIA L4` (`22.03` GB VRAM), `235.44` GB free disk, Python `3.13.18`, `torch 2.14.1+cu130` (CUDA `13.0`), `transformers 5.24.1`, `av 19.1.0`, `qwen_vl_utils 0.0.14`, `pydantic 2.14.4` | **PASS** |
| **Approved Fixture & SHA-256 (Cell 2)** | `aisle-close.mp4` (`taltech-aisle-close-crop`), SHA-256 `373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430` | Exact match; `sha256_verified: true` | **PASS** |
| **Ordered Frame Sampling (Cell 3a)** | Up to `6` ordered frames within `500,000` px budget, monotonic `pts_us` | `num_frames: 6`, `pts_us_ordered: [0, 2375000, 4750000, 7166666, 9541666, 11958333]`, `monotonic_pts_verified: true` | **PASS** |
| **Inference Timing & VRAM (Cell 3b)** | Record `model_load_s`, `inference_latency_s`, `peak_vram_mb` | `model_load_s: 36.597`, `inference_latency_s: 19.121`, `peak_vram_mb: 4194.41` | **PASS** |
| **JSON Shape & Parse (Cell 3b)** | Valid JSON matching `VL1SmokeObservation` shape | `parsed_output` populated cleanly (`6` events, no truncation) | **PASS (shape only)** |
| **Frame Reference Grounding** | All `approximate_frame_indices` in sampled IDs (`0..5`) | Model returned `[3], [4], [5], [6], [7], [8]` (`6, 7, 8` out-of-range for `0..5`; `7, 8` out-of-range even under `1..6`) | **FAIL** |
| **Notebook & Generation Provenance** | Actual notebook/git revision and `max_new_tokens` recorded | `frameflux_commit: b77db621...` is a static notebook string; `max_new_tokens` and `notebook_sha256` absent from uploaded JSON | **FAIL / UNVERIFIED** |

## 2. Fact Separation & Root Cause

- **Verified Facts:**
  - `NVIDIA L4` loaded `Qwen/Qwen3-VL-2B-Instruct@89644892e4d8` in `36.597s` (`4194.41` MB peak VRAM).
  - `aisle-close.mp4` (`taltech-aisle-close-crop`) passed SHA-256 verification.
  - The sampler decoded and ordered `6` frames with verified monotonic `pts_us_ordered: [0, 2375000, 4750000, 7166666, 9541666, 11958333]`.
  - Inference completed in `19.121s` and produced complete, parseable JSON (`parsed_output` preserved).
- **Unverified Model Claims:**
  - `parsed_output.temporal_order_verified: true`, `observed_classes`, and `events` temporal/class/zone descriptions are unverified model outputs—not ground truth—and `events` reference non-existent frame indices (`6, 7, 8`).
- **Root Cause:**
  1. `ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb` Cell 3b passed images without explicit per-frame `sampled_frame_id` labels and only checked JSON shape (`approximate_frame_indices: list[int]`), so out-of-range indices (`6, 7, 8`) were erroneously marked `schema_valid: true`.
  2. Cell 4 hardcoded `"frameflux_commit": "b77db621a9284e24a8134b21ec6494f10fa55376"` and omitted `generation_config` (`max_new_tokens`).

## 3. Fixes Applied & Closure Requirement

- **Fixed in Repo:**
  - Added [`vision/contracts/vl1_smoke.py`](../../../vision/contracts/vl1_smoke.py) (`validate_vl1_smoke_output`, `build_vl1_smoke_prompt`) to validate every `approximate_frame_indices` entry against `sampled_frame_ids` while preserving `parsed_output`.
  - Updated [`ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb`](../../../ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb) Cells 3a, 3b, and 4 to label each frame with `sampled_frame_id` and `pts_us`, enforce frame-reference bounds validation, and export `generation_config`, `sampled_frame_ids`, `sampled_frames`, `frame_references_valid`, `out_of_range_frame_indices`, dynamic `frameflux_commit`, and `notebook_sha256`.
  - Added unit tests in [`vision/tests/test_vl1_smoke.py`](../../../vision/tests/test_vl1_smoke.py).
- **To Close `VL.1.2`:** Re-run updated Cells 3a, 3b, and 4 of `ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb` in Colab and confirm `schema_valid: true` and `frame_references_valid: true`.
