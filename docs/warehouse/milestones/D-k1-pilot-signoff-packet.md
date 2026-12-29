# K.1 (`Warehouse_027`) Pilot Sign-Off Packet & Full-Packet Batching Readiness

Status: **PILOT DRAFTED (`0` HUMAN-REVIEWED) / REMAINING `276` FRAMES BATCHED FOR REVIEW**
CVAT Pilot Job: [`http://127.0.0.1:8080/tasks/5/jobs/3`](http://127.0.0.1:8080/tasks/5/jobs/3) (`k1_warehouse027_heldout_pilot`, `24` frames)
Contract Reference: [`docs/warehouse/milestones/ML.6-label-contract.md`](ML.6-label-contract.md) & [`docs/warehouse/milestones/ML.6-heldout-run-spec.md`](ML.6-heldout-run-spec.md)
Split Manifest: [`ml/datasets/manifests/splits.json`](../../../ml/datasets/manifests/splits.json) (`v1.0.0`, remains **unfrozen** pending human review)

---

## 1. Pilot (`Job #3`) Summary & Export Integrity

- **Drafted vs. Reviewed Counts:**
  - **Pilot frames:** `24` (`0..11` = `Camera_0000.mp4` `recording_id=22222222-2222-4222-8222-222222220270`; `12..23` = `Camera_0001.mp4` `recording_id=22222222-2222-4222-8222-222222220271`).
  - **Drafted:** `11` tracks (`8` on `Camera_0000` in CVAT frames `0..4`, `3` on `Camera_0001` in CVAT frames `12..16`; `56` total boxes across `10` covered frames) + `1` zone-crossing event (`ev-k1-1`: `object_entered_zone` for `wh027-c0-person-whitehoodie` at CVAT frame `4`). Remaining `12` frames (`5..10`, `17..22`) are `coverage_state="gap"`, and `2` frames (`11`, `23` at `48,000,000 us`) are `coverage_state="excluded"` (`ambiguous_occlusion`).
  - **Reviewed:** `0` (`reviewed: false`, `review_status: "pending_human_review"`, `annotation_revision: "draft-pilot-wave6"`).
- **Exported XML Integrity (`%TEMP%\frameflux-cvat-pilot\exports\job3_extracted\annotations.xml`):**
  - Confirmed `k1-forklift-1` and `k1-pallet-1` (from the earlier roundtrip smoke test) are **excluded** (`0` occurrences).
  - Confirmed all `11` draft tracks (`id="0"`..`"10"`) are **preserved** and mapped cleanly into `%TEMP%\frameflux-cvat-pilot\validated\job3_ml6_pilot.json` with `0` schema/timestamp/lineage/geometry errors (only the expected `reviewed=false` gate).

---

## 2. Zone Geometry (`geometry_revision=1`)

Both `z-camera_0000-aisle` (`Camera_0000.mp4`) and `z-camera_0001-aisle` (`Camera_0001.mp4`) share:

- **Polygon (normalized `[0, 1]`):** `[(0.15, 0.25), (0.65, 0.25), (0.65, 0.85), (0.15, 0.85)]`
- **`geometry_sha256`:** `f909a12a2e63e7f36e6810eb85eca1f5f53e5572cac9927a0c7d047b7ae08a3a`
- **Rule settings:** `kind="aisle"`, `revision=1`, `anchor_policy="bottom_center"`, `boundary_policy="inclusive"`, `min_dwell_ms=200`, `confirm_samples=2`, `classes=["forklift", "pallet", "pallet_truck", "person"]`

---

## 3. Confirmed Track Evidence & Remaining Human Judgment Calls

| Item / Track | CVAT Frame Link(s) | Verified Evidence in Draft | Remaining Human Judgment Call |
|---|---|---|---|
| `wh027-c0-person-whitehoodie` (`person`) | [`?frame=0`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=0) – [`?frame=4`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=4) | Frames `0..3`: `bottom_center` `(0.8203, 0.9991)` → `(0.8503, 0.9991)` → `(0.8971, 0.9991)` → `(0.8151, 0.9991)` (outside `x ∈ [0.15, 0.65]`). Frame `4` (`19.2 s`, video frame `576`): `bottom_center` `(0.4154, 0.6250)` inside `z-camera_0000-aisle` → confirms `object_entered_zone` (`ev-k1-1`, `geometry_revision=1`, `initial_occupancy=false`). | Confirm box tightness and `object_entered_zone` timestamp at frame `4`. |
| `wh027-c0-person-greyhoodie` (`person`) | [`?frame=3`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=3) – [`?frame=4`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=4) | Enters lower-left foreground edge-cropped at frame bottom (`y2=0.9991`), `bottom_center` `(0.2383, 0.9991)` and `(0.3477, 0.9991)` (outside zone), `visibility="ambiguous"`. | Confirm `"ambiguous"` visibility (or keep/adjust bottom-edge box) across frames `3–4`. |
| `wh027-c1-person-yellow` (`person`) | [`?frame=12`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=12) – [`?frame=16`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=16) | Partially occluded behind cart `H.52` / column across all 5 frames (`occluded="1"`, `visibility="occluded"`, `bottom_center` `(0.3919..0.3906, 0.3241)`). | Confirm `"occluded"` box placement and visibility across frames `12–16`. |
| **Unlabeled ground AMR / robot** | [`?frame=0`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=0) – [`?frame=4`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=4), [`?frame=12`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=12) – [`?frame=16`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=16) | 4-wheeled ground AMR in the aisle; **not** in `ml/configs/taxonomy.yaml` `canonical_classes` (`forklift`, `pallet`, `pallet_truck`, `box`, `container`, `stillage`, `person`, `truck`, `van`, `trolley`). | **Policy decision:** Under `taxonomy.yaml` `unknown_label_policy` / `ignore_region_policy`, decide whether to leave unlabeled or box as `ignore` (so detector FPs on the AMR are masked from FP/FN eval). |
| **Unlabeled wheeled cart `H.52`** | [`?frame=12`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=12) – [`?frame=16`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=16) | Stationary wheeled cart/trolley labeled `H.52` on the left aisle edge; **not** `forklift` or `pallet_truck`. | **Policy decision:** Box as `ignore` under the 6-class K.1 pilot (`forklift`, `pallet`, `pallet_truck`, `person`, `box`, `ignore`), or add `trolley` from `taxonomy.yaml` to the full-packet CVAT label spec. |
| **Remaining pilot `gap` frames** | [`?frame=5`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=5) – [`?frame=10`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=10), [`?frame=17`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=17) – [`?frame=22`](http://127.0.0.1:8080/tasks/5/jobs/3?frame=22) | Currently `coverage_state="gap"` (`0` boxes). | Annotate or confirm `excluded` before setting `reviewed: true`. |

---

## 4. Remaining 300-Frame Packet Batching & Scoring Readiness

### 4.1 Batching Summary (`.tmp-d/k1_batches/`, outside Git)

- Executed `scripts/warehouse/cvat_k1_heldout_roundtrip.py prepare-batches` against `ml/datasets/labels/k1_warehouse027_review_packet.json` and disk media in `Warehouse_027/videos/`:
  - **`verify-packet`:** `valid: true`, `sequence_count: 2`, `frame_count: 150` per camera (`300` total), disk SHA-256 verified (`Camera_0000.mp4`: `7a56955a524e8454ba63df4878a1634fba6f8f59a6136fce9b7a35c2b54a8caa`; `Camera_0001.mp4`: `bf1bb1fd71a811cfdab83bdad01c0c4cf426124f3e7e6635a77bbdc23f68cb45`).
  - **`prepare-batches`:** `12` batches (`batch_001.json`..`batch_012.json` + `batch_plan.json`), `276` remaining frames (`exclude_pilot_frames: true`, `12` frames/seq/batch = `24` frames in batches `1..11`, `6` frames/seq = `12` frames in batch `12`), preserving `recording_id`s, monotonic timestamps, `geometry_revision=1`, and `recording_group="grp_smartspaces_027"` (`splits.json` remains `v1.0.0` unfrozen).

### 4.2 Candidate-Independent Validation & Post-Review Commands

- **Current `validate_k1_heldout_inputs.py` status:** `ready_for_heldout_run: false` (`missing_inputs`: `ml/datasets/labels/k1_heldout_test_v1.json`, `reports/ML.6/k1_heldout_predictions.json`; `detector_readiness.valid: true`, `error_count: 0`, awaiting frozen `ML.5` candidate weights/release).
- **Exact commands once human review completes and C supplies the frozen `ML.5` candidate:**

```bash
# 1. Merge human-reviewed CVAT batch exports into the frozen K.1 held-out manifest
python scripts/warehouse/cvat_k1_heldout_roundtrip.py merge-batches \
  --inputs <reviewed_pilot_and_batch_ml6_jsons...> \
  --out ml/datasets/labels/k1_heldout_test_v1.json \
  --annotation-revision human-review-ml3-v1 \
  --reviewed

# 2. Validate manifest + frozen ML.5 detector release + predictions readiness
python scripts/warehouse/validate_k1_heldout_inputs.py \
  --manifest ml/datasets/labels/k1_heldout_test_v1.json \
  --predictions reports/ML.6/k1_heldout_predictions.json \
  --splits ml/datasets/manifests/splits.json \
  --taxonomy ml/configs/taxonomy.yaml \
  --detector-release ml/registry/detector_release.yaml \
  --candidate-section opt_in_candidate \
  --require-ready

# 3. Run ML.6 held-out scoring (IDF1, HOTA, +/- 1 s zone-event P/R)
python benchmarks/warehouse_eval.py \
  --ml6-manifest ml/datasets/labels/k1_heldout_test_v1.json \
  --predictions reports/ML.6/k1_heldout_predictions.json \
  --splits ml/datasets/manifests/splits.json \
  --taxonomy ml/configs/taxonomy.yaml \
  --out reports/ML.6/k1_heldout_eval_report.json
```
