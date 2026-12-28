# Milestone S1 — Wave 5 Reconciliation & Qwen3-VL 2B Audit

Branch: `work/warehouse-b-qwen-audit` (from `origin/dev` `67b9f16bc1bdb2425dd7608734a120cb918f38a6`)

## 1. Strict Evidence Separation

| Evidence Layer | Scope | Status |
|---|---|---|
| `OP.2` DVC `3.67.1` local remote restore (PR #21) | 4 A.3 fixtures, `5 files pushed`, `0` SHA-256 mismatches | **CREDITED** (reused from merged Wave 4) |
| `OP.2` Live FiftyOne `1.22.1` roundtrip | `fiftyone==1.22.1` + `fiftyone-db==1.4.1`, `12/12` samples + `4/4` `COCODetectionDataset` + sidecar | **PASSED** (reused from merged Wave 4) |
| `OP.2` Live CVAT `2.87.0` roundtrip | Isolated `127.0.0.1:8080`, `cvat-sdk==2.87.0`, `12/12` decoded A.3 frames + sidecar re-join | **PASSED** (reused from merged Wave 4) |
| `VL.2` Ordered clip sampler | `vision/sampling/clip_sampler.py` + `vision/tests/test_vl2_sampler.py` | **PASSED** (reused from merged Wave 4) |
| `VL.1.2` Qwen3-VL 2B Colab smoke (Wave 5 rerun) | `Qwen/Qwen3-VL-2B-Instruct@89644892e4d8` on `NVIDIA L4`, `aisle-close.mp4`, `6` frames (`0..5`) | **OPEN / PARTIAL** (runtime, SHA-256, sampling, timing, JSON parse verified; `approximate_frame_indices` returned `[3..8]` with `6, 7, 8` out-of-range; provenance/generation config missing in JSON) |

## 2. Wave 5 Qwen3-VL 2B Audit Summary

- Full audit in [`docs/warehouse/milestones/VL.1.2-evidence.md`](VL.1.2-evidence.md) and [`reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json`](../../../reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json).
- Verified: `NVIDIA L4` (`22.03` GB VRAM), `aisle-close.mp4` SHA-256 (`373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430`), `6` ordered frames (`pts_us_ordered: [0, 2375000, 4750000, 7166666, 9541666, 11958333]`), `model_load_s=36.597`, `inference_latency_s=19.121`, `peak_vram_mb=4194.41`, and complete JSON parse.
- Failures surfaced:
  1. Model returned `approximate_frame_indices` `[3], [4], [5], [6], [7], [8]` against `6` sampled frames (`0..5`), so `6, 7, 8` are out-of-range (and `7, 8` are out-of-range even under `1..6`).
  2. Notebook Cell 3b only validated JSON shape, marking `schema_valid: true` despite invalid frame references.
  3. Notebook Cell 4 hardcoded `frameflux_commit` (`b77db621...`) and omitted `max_new_tokens` / `notebook_sha256`.
- Evidence path fixed in [`vision/contracts/vl1_smoke.py`](../../../vision/contracts/vl1_smoke.py), [`vision/tests/test_vl1_smoke.py`](../../../vision/tests/test_vl1_smoke.py), and [`ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb`](../../../ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb).

## 3. Readiness Summary (`OP.2`, `VL.1.2`, `VL.2`, `S1`)

- **`OP.2`:** **PASSED / VERIFIED LIVE** (DVC `3.67.1`, FiftyOne `1.22.1`, CVAT `2.87.0`).
- **`VL.2`:** **PASSED** (`clip_sampler.py` + unit tests).
- **`VL.1.2`:** **OPEN / PARTIAL** (evidence path fixed; requires fresh Colab rerun of updated `ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb`).
- **`S1`:** **OPEN** (remains open until the fresh `VL.1.2` Colab rerun passes with `schema_valid: true` and `frame_references_valid: true`).
