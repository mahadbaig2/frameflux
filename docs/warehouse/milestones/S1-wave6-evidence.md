# Milestone S1 — Wave 6 Reconciliation & Qwen3-VL 2B Audit

Branch: `work/warehouse-b-qwen-v2` (from `origin/dev` `8a59a35ad85b74cdaabad48fb6d7f8dad4c5eab4`)

## 1. Strict Evidence Separation

| Evidence Layer | Scope | Status |
|---|---|---|
| `OP.2` DVC `3.67.1` local remote restore (PR #21) | 4 A.3 fixtures, `5 files pushed`, `0` SHA-256 mismatches | **CREDITED** (reused from merged Wave 4) |
| `OP.2` Live FiftyOne `1.22.1` roundtrip | `fiftyone==1.22.1` + `fiftyone-db==1.4.1`, `12/12` samples + `4/4` `COCODetectionDataset` + sidecar | **PASSED** (reused from merged Wave 4) |
| `OP.2` Live CVAT `2.87.0` roundtrip | Isolated `127.0.0.1:8080`, `cvat-sdk==2.87.0`, `12/12` decoded A.3 frames + sidecar re-join | **PASSED** (reused from merged Wave 4) |
| `VL.2` Ordered clip sampler | `vision/sampling/clip_sampler.py` + `vision/tests/test_vl2_sampler.py` | **PASSED** (reused from merged Wave 4) |
| `VL.1.2` Qwen3-VL 2B Colab smoke (Wave 6 rerun) | `Qwen/Qwen3-VL-2B-Instruct@89644892e4d8` on `Tesla T4`, `aisle-close.mp4`, `6` frames (`0..5`) | **PASSED** (`schema_valid=true`, `frame_references_valid=true`, `out_of_range_frame_indices=[]`, `31.724 s` inference, `4316.2` MB peak VRAM) |

## 2. Wave 6 Qwen3-VL 2B Audit Summary

- Full audit in [`docs/warehouse/milestones/VL.1.2-evidence.md`](VL.1.2-evidence.md) and [`reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json`](../../../reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json).
- Verified smoke facts:
  - `Tesla T4` (`14.56` GB VRAM) loaded `Qwen/Qwen3-VL-2B-Instruct@89644892e4d8` in `64.817 s` (`4316.2` MB peak VRAM).
  - `aisle-close.mp4` (`taltech-aisle-close-crop`) passed SHA-256 verification (`373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430`).
  - `6` ordered frames (`sampled_frame_ids: [0, 1, 2, 3, 4, 5]`, monotonic `pts_us_ordered: [0, 2375000, 4750000, 7166666, 9541666, 11958333]`), `generation_config: {"max_new_tokens": 512, "do_sample": false}`, `inference_latency_s: 31.724`.
  - Independent `validate_vl1_smoke_output` (`vision/contracts/vl1_smoke.py`) verification on `parsed_output` with `sampled_frame_ids=[0, 1, 2, 3, 4, 5]` confirmed `schema_valid=true`, `frame_references_valid=true`, `out_of_range_frame_indices=[]`, and all cited `approximate_frame_indices` (`[2]`, `[2, 3, 4]`, `[5]`) within `0..5`.
- Provenance & claim boundaries:
  - `frameflux_commit` and `notebook_sha256` are preserved as `null` because Colab executed outside a cloned Git repository (Cell 4 `git rev-parse HEAD` and local notebook file lookup returned `None`); exported schema matches `ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb` on `dev` (`ce21c6fd` / `8a59a35a`).
  - Model-generated `observed_classes`, event descriptions, and `temporal_order_verified` are treated as model output rather than ground truth.

## 3. Readiness Recommendation (`OP.2`, `VL.1.2`, `VL.2`, `S1`)

- **`OP.2`:** **PASSED** (DVC `3.67.1`, FiftyOne `1.22.1`, CVAT `2.87.0`).
- **`VL.1` / `VL.1.2`:** **READY TO CLOSE** (Wave 6 Colab smoke rerun passed with `schema_valid=true` and `frame_references_valid=true`).
- **`VL.2`:** **READY TO CLOSE** (`vision/sampling/clip_sampler.py` and `vision/tests/test_vl2_sampler.py` already passed; upstream `VL.1` / `VL.1.2` smoke dependency is now satisfied).
- **`S1`:** **READY TO CLOSE** (all dependencies `B.1..B.5`, `ML.3`, `OP.2`, `VL.1`/`VL.1.2`, and `VL.2` have passed).
