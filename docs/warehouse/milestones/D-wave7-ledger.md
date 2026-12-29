# K.1 (`Warehouse_027`) Wave 7 Execution Ledger

Status: **AGENT-VISUALLY-REVIEWED (`0` HUMAN-REVIEWED) / EXPLORATORY `ml6_sequence_v1` PACKET MERGED**
CVAT Pilot Job: [`http://127.0.0.1:8080/tasks/5/jobs/3`](http://127.0.0.1:8080/tasks/5/jobs/3) (`k1_warehouse027_heldout_pilot`, `24` frames)
Split Manifest: [`ml/datasets/manifests/splits.json`](../../../ml/datasets/manifests/splits.json) (`v1.0.0`, remains **unfrozen** pending human sign-off)
Taxonomy Policy: [`ml/configs/taxonomy.yaml`](../../../ml/configs/taxonomy.yaml) (`schema_version=1`, `ignore_region_policy: exclude_from_positive_and_negative_loss_and_eval`)

---

## 1. Exact Counts & Review State

| Metric | `Camera_0000.mp4` (`22222222-...-0270`) | `Camera_0001.mp4` (`22222222-...-0271`) | Total |
|---|---:|---:|---:|
| **Total sampled frames** | `150` | `150` | **`300`** |
| **Pilot (`Job #3`) frames** | `12` (`0..11`) | `12` (`12..23`) | **`24`** |
| **Batched (`batch_001..012`) frames** | `138` | `138` | **`276`** |
| **Agent-visually-reviewed (`covered`)** | `149` | `149` | **`298`** |
| **Excluded (`48,000,000 us` `ambiguous_occlusion`)** | `1` | `1` | **`2`** |
| **Gap frames** | `0` | `0` | **`0`** |
| **Human-reviewed (`reviewed=true`)** | `0` | `0` | **`0`** |
| **Tracks** | `10` | `5` | **`15`** |
| **Bounding boxes** | `1403` | `657` | **`2060`** |
| **Zone-crossing events** | `1` (`ev-k1-1`) | `0` | **`1`** |

- Packet review flags: `agent_reviewed: true`, `human_reviewed: false`, `reviewed: false`, `review_status: "pending_human_review"`.
- No candidate detector was used to generate any held-out or exploratory labels.

---

## 2. Pilot (`Job #3`) Completion & Visual Inspection

- **Visual inspection:** Extracted and inspected all `24` frames (`0..11` `Camera_0000`, `12..23` `Camera_0001`) in `.tmp-d/pilot_frames/` (outside Git).
- **Verified pilot decisions:**
  - `wh027-c0-person-whitehoodie`: outside `z-camera_0000-aisle` on frames `0..3`, confirmed `object_entered_zone` (`ev-k1-1`, `geometry_revision=1`) at CVAT frame `4` (`19,200,000 us` / `2026-12-24T00:00:19.200000+00:00`).
  - `wh027-c0-person-greyhoodie`: kept `visibility="ambiguous"` on bottom edge-cropped frames `3..4` (crossing unestablished), extended as `visible` across `5..9, 11`.
  - `wh027-c1-person-yellow`: verified `occluded=True`, `visibility="occluded"` behind cart `H.52` on frames `12..16` (extended to `17`).
  - **`ignore` policy (`taxonomy.yaml`):** added `wh027-c0-ignore-amr`, `wh027-c1-ignore-amr`, and `wh027-c1-ignore-cart-h52`.
  - **Remaining pilot frames (`5..11`, `17..23`):** annotated all clear visible objects (`11` covered + `1` excluded at `48,000,000 us` per camera).
  - **Smoke tracks:** confirmed `k1-forklift-1` and `k1-pallet-1` are absent (`0` occurrences).
- **Pilot artifacts (`%TEMP%`, outside Git):**
  - Export ZIP (`CVAT for video 1.1`): `%TEMP%\frameflux-cvat-pilot\exports\job3_k1_heldout_pilot_v2.zip`
  - Extracted XML: `%TEMP%\frameflux-cvat-pilot\exports\job3_extracted_v2\annotations.xml`
  - Mapped `ml6_sequence_v1`: `%TEMP%\frameflux-cvat-pilot\validated\job3_ml6_pilot_v2.json` (`annotation_revision="agent-review-pilot-v2@wave7"`, `107` Cam0 boxes + `50` Cam1 boxes, `1` event).

---

## 3. 12-Batch Processing & Merged Packet

- **Inputs:** `batch_001.json`..`batch_012.json` (`276` frames) from `D:\Organized\Projects\FrameFlux\frameflux-d-wave6\.tmp-d\k1_batches\`, visually inspected via representative frames across all 12 batches (`Camera_0000` & `Camera_0001`).
- **Batch `ml6_sequence_v1` outputs:** `%TEMP%\frameflux-cvat-pilot\batches_ml6\batch_001_ml6.json`..`batch_012_ml6.json`.
- **Merged exploratory packet:** `%TEMP%\frameflux-cvat-pilot\exploratory_k1_packet\k1_warehouse027_agent_reviewed_v1.json` (`annotation_revision="agent-review-ml3-v1@wave7"`, `agent_reviewed: true`, `human_reviewed: false`, `reviewed: false`).

---

## 4. Validator Output & Scoring Commands

### 4.1 `validate_k1_heldout_inputs.py` Result

Running `scripts/warehouse/validate_k1_heldout_inputs.py` against `k1_warehouse027_agent_reviewed_v1.json`:
- `ready_for_heldout_run`: `false` (expected: `reports/ML.6/k1_heldout_predictions.json` not provided and `reviewed=false`)
- `detector_readiness`: `ready: true`, `valid: true`, `release_id: "frameflux-detector-baseline-v1"`, `model_id: "roboflow:rfdetr-nano"`, `error_count: 0`
- `manifest_validation`: `sequence_count: 2`, `error_count: 3` — **only** the 3 expected `unreviewed_annotations` (`reviewed=false`) gates; `0` schema, timestamp, lineage, split-isolation, taxonomy, or geometry errors.

### 4.2 Exact Scoring Commands (`benchmarks/warehouse_eval.py`)

```bash
# Exploratory scoring on the agent-reviewed packet (non-final, reviewed=false):
python benchmarks/warehouse_eval.py \
  --ml6-manifest "%TEMP%/frameflux-cvat-pilot/exploratory_k1_packet/k1_warehouse027_agent_reviewed_v1.json" \
  --predictions reports/ML.6/k1_exploratory_predictions.json \
  --splits ml/datasets/manifests/splits.json \
  --taxonomy ml/configs/taxonomy.yaml \
  --out reports/ML.6/k1_exploratory_eval_report.json

# Final held-out K.1 gate & scoring (once human review sets reviewed=true and ML.5 candidate freezes):
python scripts/warehouse/validate_k1_heldout_inputs.py \
  --manifest ml/datasets/labels/k1_heldout_test_v1.json \
  --predictions reports/ML.6/k1_heldout_predictions.json \
  --splits ml/datasets/manifests/splits.json \
  --taxonomy ml/configs/taxonomy.yaml \
  --detector-release ml/registry/detector_release.yaml \
  --candidate-section opt_in_candidate \
  --require-ready

python benchmarks/warehouse_eval.py \
  --ml6-manifest ml/datasets/labels/k1_heldout_test_v1.json \
  --predictions reports/ML.6/k1_heldout_predictions.json \
  --splits ml/datasets/manifests/splits.json \
  --taxonomy ml/configs/taxonomy.yaml \
  --out reports/ML.6/k1_heldout_eval_report.json
```
