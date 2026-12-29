# Milestone VL.1.2 — Qwen3-VL 2B Colab Smoke Evidence (Wave 6 Audit)

Status: **PASSED (Wave 6 Colab rerun verified on `Tesla T4`: SHA-256 fixture, 6 ordered frames `0..5`, `31.724 s` inference, `4316.2` MB peak VRAM, `schema_valid=true`, `frame_references_valid=true`; `frameflux_commit` and `notebook_sha256` preserved as `null` per standalone Colab execution)**
Notebook: [`ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb`](../../../ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb)
Evidence JSON: [`reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json`](../../../reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json)
Validator & Tests: [`vision/contracts/vl1_smoke.py`](../../../vision/contracts/vl1_smoke.py), [`vision/tests/test_vl1_smoke.py`](../../../vision/tests/test_vl1_smoke.py)

## 1. Acceptance Criteria Audit (against `VL.1.2-colab-smoke.md`)

| Criterion | Expected | Observed in Wave 6 Evidence | Status |
|---|---|---|---|
| **Checkpoint & Revision** | `Qwen/Qwen3-VL-2B-Instruct`, `89644892e4d8`, `Apache-2.0`, `pytorch_transformers` | `Qwen/Qwen3-VL-2B-Instruct`, `89644892e4d8`, `Apache-2.0`, `pytorch_transformers` | **PASS** |
| **GPU & Environment (Cell 1b)** | CUDA GPU (`T4` or `L4`), `transformers>=4.57.0`, `qwen-vl-utils>=0.0.14`, `av>=12.0.0`, `pydantic>=2.0` | `Tesla T4` (`14.56` GB VRAM), `235.44` GB free disk, Python `3.13.18`, `torch 2.14.1+cu130` (CUDA `13.0`), `transformers 5.24.1`, `av 19.1.0`, `qwen_vl_utils 0.0.14`, `pydantic 2.14.4` | **PASS** |
| **Approved Fixture & SHA-256 (Cell 2)** | `aisle-close.mp4` (`taltech-aisle-close-crop`), SHA-256 `373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430` | Exact match; `sha256_verified: true` | **PASS** |
| **Ordered Frame Sampling (Cell 3a)** | Up to `6` ordered frames within `500,000` px budget, monotonic `pts_us`, explicit `sampled_frame_ids` | `num_frames: 6`, `sampled_frame_ids: [0, 1, 2, 3, 4, 5]`, `pts_us_ordered: [0, 2375000, 4750000, 7166666, 9541666, 11958333]`, `monotonic_pts_verified: true` | **PASS** |
| **Inference Timing, Config & VRAM (Cell 3b)** | Record `model_load_s`, `inference_latency_s`, `peak_vram_mb`, `generation_config` | `model_load_s: 64.817`, `inference_latency_s: 31.724`, `peak_vram_mb: 4316.2`, `generation_config: {"max_new_tokens": 512, "do_sample": false}` | **PASS** |
| **JSON Shape & Parse (Cell 3b)** | Valid JSON matching `VL1SmokeObservation` shape | `parsed_output` populated cleanly (`3` events, no truncation) | **PASS** |
| **Frame Reference Grounding** | All `approximate_frame_indices` in sampled IDs (`0..5`) | Model returned `[2]`, `[2, 3, 4]`, `[5]`; independent `validate_vl1_smoke_output(..., sampled_frame_ids=list(range(6)))` verified `schema_valid=true`, `frame_references_valid=true`, `out_of_range_frame_indices=[]` | **PASS** |
| **Notebook & Generation Provenance** | `generation_config` recorded; Cell 4 git/notebook metadata exported | `generation_config` recorded; `frameflux_commit: null` and `notebook_sha256: null` in standalone Colab runtime (schema matches `dev` `ce21c6fd` / `8a59a35a`) | **VERIFIED (Colab standalone)** |

## 2. Provenance & Fact Separation

- **Why `frameflux_commit` and `notebook_sha256` are `null`:**
  - `ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb` Cell 4 resolves `frameflux_commit` via `git rev-parse HEAD` and `notebook_sha256` via `Path("ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb").is_file()`.
  - When opened directly in Google Colab from GitHub, the runtime executes in `/content` without a cloned `.git` repository or local `ml/notebooks/` tree, so both fields export as `null`.
  - These `null` values are preserved verbatim in [`reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json`](../../../reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json). The exported payload structure (`generation_config: {"max_new_tokens": 512, "do_sample": false}`, `sampled_frame_ids`, `sampled_frames`, `frame_references_valid`, `out_of_range_frame_indices`) matches [`ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb`](../../../ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb) on `dev` (`ce21c6fd` / `8a59a35a`).
- **Verified Smoke Facts:**
  - `Tesla T4` (`14.56` GB VRAM) loaded `Qwen/Qwen3-VL-2B-Instruct@89644892e4d8` in `64.817 s` (`4316.2` MB peak VRAM).
  - `aisle-close.mp4` (`taltech-aisle-close-crop`) passed SHA-256 verification.
  - The sampler decoded and ordered `6` frames (`sampled_frame_ids: [0, 1, 2, 3, 4, 5]`) with verified monotonic `pts_us_ordered: [0, 2375000, 4750000, 7166666, 9541666, 11958333]`.
  - Inference completed in `31.724 s` with `max_new_tokens=512`, `do_sample=false`.
  - Independent local execution of `validate_vl1_smoke_output` (`vision/contracts/vl1_smoke.py`) on `parsed_output` with `sampled_frame_ids=list(range(6))` confirmed `schema_valid=true`, `frame_references_valid=true`, `out_of_range_frame_indices=[]`, and every cited frame index (`2, 3, 4, 5`) in `0..5`.
- **Unverified Model Claims:**
  - `parsed_output.observed_classes` (`["forklift", "pallet", "person"]`), event descriptions, and `temporal_order_verified: true` are treated strictly as model output—not ground-truth labels.

## 3. Closure Assessment

- `VL.1.2` Colab smoke acceptance criteria are **satisfied**.
