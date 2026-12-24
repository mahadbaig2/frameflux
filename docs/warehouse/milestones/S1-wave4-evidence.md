# Milestone S1 — Wave 4 Live CVAT Roundtrip & Qwen3-VL 2B Verification

Branch: `work/warehouse-b-cvat` (from `origin/dev` `fefcacdcac4c8d25fe911b92482a02b054307e45`)

## 1. Strict Evidence Separation

| Evidence Layer | Scope | Status |
|---|---|---|
| Local JSON / DVC-layout roundtrip | `ml/datasets/validation/roundtrip.py` + `ml/tests/test_op2_roundtrip.py` | **PASSED** (local JSON only) |
| PR #21 DVC `3.67.1` local remote restore | 4 A.3 fixtures, `5 files pushed`, `0` SHA-256 mismatches | **CREDITED** (single-host local remote) |
| Live FiftyOne roundtrip (prior wave) | `fiftyone==1.22.1` + `fiftyone-db==1.4.1` (`12/12` samples + `4/4` `COCODetectionDataset` + sidecar) | **PASSED** |
| **Live CVAT v2.87.0 roundtrip (this wave)** | Isolated local CVAT Compose stack (`127.0.0.1:8080`), `cvat-sdk==2.87.0`, `12/12` decoded A.3 frames + sidecar re-join | **PASSED** |
| **VL.1.2 Qwen3-VL 2B Colab smoke** | `Qwen/Qwen3-VL-2B-Instruct@89644892e4d8` on `NVIDIA L4` (`aisle-close.mp4`, 6 ordered frames) | **PARTIAL** (runtime, SHA-256, sampling, timing verified; `schema_valid: false` due to `max_new_tokens=256` JSON truncation) |
| **VL.2 Ordered clip sampler** | `vision/sampling/clip_sampler.py` + `vision/tests/test_vl2_sampler.py` | **PASSED** |

## 2. Live CVAT v2.87.0 Verification (Observed)

- **Isolated Stack:** Local CVAT `v2.87.0` Compose stack (`frameflux-cvat`) bound strictly to `127.0.0.1:8080` (`GET /api/server/about` -> `200 OK`, version `2.87.0`). Credentials provided via runtime environment variables (`CVAT_HOST`, `CVAT_USERNAME`, `CVAT_PASSWORD`; not committed to Git).
- **Harness & Sidecar Implementation (`ml/datasets/validation/live_tools.py`, `scripts/warehouse/verify_op2_live_tools.py`):**
  - Decodes real frames from approved A.3 fixtures (`decode_frame_at_offset`) into stable sample-ID filenames (`{sample_id}.jpg` with `:` sanitized for cross-platform safety).
  - Writes a versioned lineage sidecar (`frameflux_lineage_sidecar.v1.json`) keyed by stable sample-ID filename.
  - Creates a live CVAT task with `ml/configs/taxonomy.yaml` categories, uploads the 12 frames, imports COCO 1.0 annotations, verifies task/job creation (`cvat_task_id: 1`, `cvat_job_count: 1`), exports `"COCO 1.0"` archive, and re-joins `frameflux_lineage` + `info.ml6_event_labels` via the sidecar.
- **Observed Result:**
  - `cvat_roundtrip: {"errors": [], "passed": true}` across `12/12` approved frames (`3` frames per fixture across `taltech-camera1`, `taltech-aisle-close-crop`, `smartspaces-warehouse-026-cam0`, `synthetic-timestamp-marker`).
  - Confirmed CVAT strips custom `frameflux_lineage` on COCO 1.0 export (`cvat_stripped_custom_lineage: true`), and `frameflux_lineage_sidecar.v1.json` restores `recording_id`, `revision_id`, `source_pts_us`, `origin_pts_us`, `recording_offset_us`, `playback_ref`, and `ml6_event_labels` without error.

## 3. VL.1.2 Qwen3-VL 2B Smoke Audit

- Full audit recorded in [`docs/warehouse/milestones/VL.1.2-evidence.md`](VL.1.2-evidence.md) and [`reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json`](../../../reports/VL.1/vl1_qwen3_vl_2b_smoke_evidence.json).
- Verified: `Qwen/Qwen3-VL-2B-Instruct` (`89644892e4d8`, `Apache-2.0`), `NVIDIA L4` (`22.03` GB VRAM, CUDA `13.0`, `torch 2.14.1+cu130`, `transformers 5.24.1`), `aisle-close.mp4` SHA-256 (`373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430`), `6` monotonically ordered frames, `model_load_s=32.785`, `inference_latency_s=14.46`, `peak_vram_mb=4187.54`.
- Remaining gap: `schema_valid=false` (`json_invalid` EOF at line 22 col 38) because `ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb` capped `max_new_tokens=256`. Updated `max_new_tokens` to `512` in the notebook for the follow-up Colab run.

## 4. Readiness Summary (`OP.2`, `VL.1.2`, `VL.2`, `S1`)

- **`OP.2`:** **READY / VERIFIED LIVE** (local DVC `3.67.1` restore credited, live FiftyOne `1.22.1` roundtrip passed, live CVAT `2.87.0` roundtrip passed with sidecar lineage preservation).
- **`VL.1.2`:** **PARTIAL** (Colab L4 smoke ran and verified model/fixture/sampling/timing; needs Colab re-run with `max_new_tokens=512` for `schema_valid: true`).
- **`VL.2`:** **PASSED** (`vision/sampling/clip_sampler.py` + `vision/tests/test_vl2_sampler.py`).
- **`S1`:** **READY FOR CLOSURE PENDING VL.1.2 SCHEMA RE-RUN** (`OP.2` live FiftyOne + live CVAT and `VL.2` are all verified; only the `VL.1.2` `max_new_tokens=512` Colab re-run remains to close `VL.1.2`).
