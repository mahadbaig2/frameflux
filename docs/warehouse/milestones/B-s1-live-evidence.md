# Subagent B — S1 Live FiftyOne Roundtrip Evidence & CVAT Blocker

Branch: `work/warehouse-b-s1-live` (from `origin/dev` `b77db621a9284e24a8134b21ec6494f10fa55376`)

## 1. Strict Evidence Separation

| Evidence Layer | Scope | Status |
|---|---|---|
| Local JSON / DVC-layout roundtrip | `ml/datasets/validation/roundtrip.py` + `ml/tests/test_op2_roundtrip.py` | **PASSED** (local JSON only) |
| PR #21 DVC `3.67.1` local remote restore | 4 A.3 fixtures, `5 files pushed`, `0` SHA-256 mismatches | **CREDITED** (single-host local remote) |
| Connectivity / Readiness probe (`--mode check`) | Package + env endpoint inspection (`probe_live_tool_readiness`) | **PASSED** (`live_fiftyone_ready: true` in isolated S1 venv; `live_cvat_ready: false`) |
| **Live FiftyOne roundtrip** | `fiftyone==1.22.1` + `fiftyone-db==1.4.1` (`12/12` samples + `4/4` `COCODetectionDataset` + sidecar) | **PASSED** |
| **Live CVAT roundtrip** | `cvat-sdk==2.87.0` installed; server unprovisioned | **BLOCKED** (multi-container / multi-GB CVAT server stack) |

## 2. Live FiftyOne Verification (Observed)

- **Isolated Environment:** `$env:TEMP\frameflux-s1-tools-venv` (`fiftyone==1.22.1`, `fiftyone-db==1.4.1`, `cvat-sdk==2.87.0`), `FIFTYONE_DATABASE_DIR=.tmp-b\fiftyone_db`, `FIFTYONE_SERVER_URI=http://127.0.0.1:5151`.
- **Harness Command (`12/12` samples across all 4 A.3 fixtures):**
  ```powershell
  python scripts/warehouse/verify_op2_live_tools.py --mode roundtrip --tool fiftyone --manifest tests/fixtures/warehouse/manifest.json --work-dir .tmp-b/op2_live --output .tmp-b/op2_live_fiftyone_report.json
  ```
  Observed: exit code `0`, `12/12` samples processed, `fiftyone_roundtrip: {"errors": [], "passed": true}`.
- **COCO Export + Versioned Sidecar Roundtrip (`4/4` real extracted frames from `aisle-close.mp4` & `timestamp_marker.mp4`):**
  - Confirmed `ds.export(..., dataset_type=fo.types.COCODetectionDataset)` drops custom `frameflux_lineage` (`coco_export_dropped_custom_lineage: true`).
  - Pairing `COCODetectionDataset` export/re-import (`fo.Dataset.from_dir`) with `frameflux_lineage_sidecar.v1.json` keyed by stable filename preserved `recording_id`, `revision_id`, `source_pts_us`, `origin_pts_us`, `recording_offset_us`, and exact-frame `playback_ref` (`sidecar_roundtrip_passed: true`, `sidecar_roundtrip_errors: []`).

## 3. CVAT Blocker

- `cvat-sdk==2.87.0` is installed in `$env:TEMP\frameflux-s1-tools-venv`, but full live CVAT server requires a multi-container compose stack (`cvat_server`, `cvat_db`, `cvat_redis_*`, `cvat_opa`, `cvat_worker_*`, `cvat_ui`, `traefik`) with multi-GB image pulls and `CVAT_HOST` + credentials, which is not provisioned on this host.

## 4. Readiness Summary (`OP.2`, `VL.1.2`, `VL.2`, `S1`)

- **`OP.2`:** Live FiftyOne roundtrip **passed** (`12/12` + `4/4` COCO+sidecar); live CVAT server **blocked** on multi-container server provisioning; local DVC `3.67.1` restore credited (PR #21).
- **`VL.1.2`:** Colab notebook [`ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb`](../../../ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb) and runbook [`docs/warehouse/milestones/VL.1.2-colab-smoke.md`](VL.1.2-colab-smoke.md) ready for Colab GPU execution (`vl1_qwen3_vl_2b_smoke_evidence.json`).
- **`VL.2`:** Ordered clip sampler (`vision/sampling/clip_sampler.py`) **passed** (`4/4` tests in `vision/tests/test_vl2_sampler.py`).
- **`S1`:** Partially verified live (FiftyOne live passed; CVAT live blocked; `VL.1.2` Colab GPU run pending in browser).
