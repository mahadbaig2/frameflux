# Wave 11 Warehouse QA Audit Report

- **QA Reviewer:** `subagent-dqa`
- **Audit Date (UTC):** `2026-12-30`
- **Baseline Branch / SHA:** `origin/dev` (`20c9f230d3046d2ea6f68b8a46a34f64580ddc20`)
- **Machine-Readable Ledger:** [`reports/QA/wave11_review_ledger.json`](../../../reports/QA/wave11_review_ledger.json)
- **Human Sign-Off Status:** `reviewed: false`, `human_reviewed: false`, `human_reviewed_pallet_labels: false`, `human_reviewed_frames: 0` (`splits.json` remains `v1.0.0`, unfrozen; `K.1`/`ML.6` official held-out scoring remains **pending**).

---

## 1. Executive Summary

| Stream | Author | Wave 11 Audit Scope | `human_reviewed` | `Warehouse_027` Isolation |
|---|---|---|---|---|
| `K.1` Held-Out `Warehouse_027` | `subagent-dqa` | Candidate-independent verification of `k1_warehouse027_agent_reviewed_v1.json` (`300` frames, `geometry_revision=1`, timestamps, track continuity, `48s` exclusions), offline `job3` visual open-case checks (`f03`, `f04`, `f12`, `f16`), `validate_k1_heldout_inputs.py`, and scoring runbook | `false` (`0` frames) | **Held-out only (`test` split)** |
| `ML.5` Wave 11 Corrected Batches & Bundle v2 | `subagent-c` | Independent structural + sampled visual QA of `batch_001..004_v3_coco.zip`, `wave11_overlays/` (`f007314` duplicate fix + `batch_001_002` + `batch_003_004` + `all_26_dups_sheet.jpg`), and `release_candidate_ml5_bundle_v2` (`1,400` train / `12` valid) | `false` (`0` frames) | **Verified (`0` in train/val)** |

---

## 2. `Warehouse_027` (`K.1` / `ML.6`) Candidate-Independent Checks

### 2.1 Packet & Offline `job3` Open-Case Verification

- **Packet Audited:** `%TEMP%\frameflux-cvat-pilot\exploratory_k1_packet\k1_warehouse027_agent_reviewed_v1.json`
  - `schema_version`: `1`, `contract`: `"ml6_sequence_v1"`, `annotation_revision`: `"agent-review-ml3-v1@wave7"`
  - `reviewed`: `false`, `agent_reviewed`: `true`, `human_reviewed`: `false`, `review_status`: `"pending_human_review"`
  - `splits.json`: `split_manifest_version = "1.0.0"` (unfrozen; `grp_smartspaces_027` not yet added to `splits.test`).
- **Per-Sequence Programmatic Verification (`300` frames total):**
  - `Camera_0000` (`22222222-2222-4222-8222-222222220270`, `source_id=11111111-1111-4111-8111-111111110270`, `epoch_id=33333333-3333-4333-8333-333333330270`, `source_sha256=7a56955a524e8454ba63df4878a1634fba6f8f59a6136fce9b7a35c2b54a8caa`):
    - `150` frames (`149` `covered`, `1` `excluded` at `frame_index=1440` / `recording_offset_us=48000000` / `2026-12-24T00:00:48+00:00`).
    - `excluded_intervals`: `[{"start_offset_us": 47950000, "end_offset_us": 48050000, "reason": "ambiguous_occlusion"}]`.
    - Monotonic `source_pts_us` and `recording_offset_us == source_pts_us - origin_pts_us` (`origin_pts_us=0`) across all `150` frames.
    - `10` tracks, `1,403` boxes (`person: 807`, `pallet: 298`, `box: 149`, `ignore: 149`; `visible: 1379`, `ambiguous: 24`), `0` non-`12`/`24`-frame track gaps.
    - `1` zone (`z-camera_0000-aisle`, `revision=1`) and `1` event (`ev-k1-1`, `object_entered_zone`, `geometry_revision=1`, `recording_offset_us=19200000`, `2026-12-24T00:00:19.200000+00:00`).
  - `Camera_0001` (`22222222-2222-4222-8222-222222220271`, `source_id=11111111-1111-4111-8111-111111110271`, `epoch_id=33333333-3333-4333-8333-333333330271`, `source_sha256=bf1bb1fd71a811cfdab83bdad01c0c4cf426124f3e7e6635a77bbdc23f68cb45`):
    - `150` frames (`149` `covered`, `1` `excluded` at `frame_index=1440` / `recording_offset_us=48000000` / `2026-12-24T00:00:48+00:00`).
    - `excluded_intervals`: `[{"start_offset_us": 47950000, "end_offset_us": 48050000, "reason": "ambiguous_occlusion"}]`.
    - Monotonic `source_pts_us` and `recording_offset_us == source_pts_us - origin_pts_us` (`origin_pts_us=0`) across all `150` frames.
    - `5` tracks, `657` boxes (`person: 359`, `ignore: 298`; `visible: 596`, `occluded: 61`), `0` non-`12`/`24`-frame track gaps.
    - `1` zone (`z-camera_0001-aisle`, `revision=1`) and `0` events.
- **Offline `job3` Visual Check (Live CVAT Offline; Inspected `%TEMP%\frameflux-cvat-pilot\frames\job3\` & `exports\job3_extracted_v2\annotations.xml`):**
  1. `greyhoodie` (`f03.jpg`, `f04.jpg`): bottom-edge cropped in `Camera_0000`, preserving `visibility="ambiguous"` (`24` boxes).
  2. `whitehoodie` / `ev-k1-1` (`f03.jpg` -> `f04.jpg`): enters `z-camera_0000-aisle` at `19,200,000 us` (`geometry_revision=1`).
  3. `yellow` (`f12.jpg`, `f16.jpg`): partially occluded behind cart `H.52` / pillar in `Camera_0001`, preserving `visibility="occluded"` (`61` boxes).
  4. `Camera_0001` background persons (`f12.jpg`, `f16.jpg`): distant unboxed background persons preserved for human attestation.
  5. `48s` exclusions (`frame_index=1440` on both cameras): `excluded_intervals` (`47950000..48050000`, `ambiguous_occlusion`) preserved.

### 2.2 Candidate-Independent Checks & Prepared Scoring Commands

- `scripts/validate_warehouse_registry.py`: **passed** (`exit 0`; `sources_count=6`, `fixtures_count=4`, `queries_count=10`, `tracker_records=84`).
- `pytest vision/tests/test_warehouse_eval.py vision/tests/test_k1_heldout_validator.py`: **17 passed**.
- `scripts/warehouse/validate_k1_heldout_inputs.py --manifest ... --candidate-section opt_in_candidate`: `exit 1` solely on the 3 expected `unreviewed_annotations` gates (`manifest`, `22222222-2222-4222-8222-222222220270`, `22222222-2222-4222-8222-222222220271`); `detector_readiness.ready = true`, `missing_inputs = ["reports/ML.6/k1_heldout_predictions.json (not provided)"]`.

Official scoring remains **blocked** until human review (`reviewed: true`), `splits.json` `v2.0.0` freeze, and a release-eligible `S2` detector candidate are complete. Prepared commands once unblocked:

```powershell
# 1. Detector comparison on val (prior to S2 freeze)
$env:PYTHONPATH = "."; python benchmarks/warehouse_detector_compare.py

# 2. Pre-flight held-out input & detector readiness gate
python scripts/warehouse/validate_k1_heldout_inputs.py `
  --manifest ml/datasets/labels/k1_heldout_test_v1.json `
  --predictions reports/ML.6/k1_heldout_predictions.json `
  --splits ml/datasets/manifests/splits.json `
  --taxonomy ml/configs/taxonomy.yaml `
  --detector-release ml/registry/detector_release.yaml `
  --candidate-section champion `
  --require-ready `
  --out reports/ML.6/k1_readiness_report.json

# 3. Official ML.6 / K.1 single-shot held-out evaluation
python benchmarks/warehouse_eval.py `
  --ml6-manifest ml/datasets/labels/k1_heldout_test_v1.json `
  --predictions reports/ML.6/k1_heldout_predictions.json `
  --splits ml/datasets/manifests/splits.json `
  --taxonomy ml/configs/taxonomy.yaml `
  --out reports/ML.6/k1_heldout_eval_report.json
```

---

## 3. Independent Structural & Visual QA of Subagent C's Wave 11 Corrections (`ML.5`)

### 3.1 Structural Checks (Batches `v3` & `release_candidate_ml5_bundle_v2`)

- **Corrected CVAT Batch Exports (`%TEMP%\frameflux-cvat-pilot\exports\`):**
  - `batch_001_v3_coco.zip` (`sha256=973db14cef8b7f81df6bf2be318aafbaf2949aedbf6c7adc629c783c3c0bd8b6`): `200` images, `1,629` annotations (`box: 600, ignore: 11, pallet: 396, person: 622`). `0` `<8px` non-ignore/non-unknown, `0` OOB, `0` `ignore`/`unknown` overlaps (`IoU > 0.5`), `0` same-class duplicates (`IoU > 0.85`).
  - `batch_002_v3_coco.zip` (`sha256=280b4d540c03a70227adf5523f46ab564b54648677348630d654e00a81cb7953`): `200` images, `1,800` annotations (`box: 592, forklift: 102, ignore: 21, pallet: 214, person: 809, unknown: 62`). `0` `<8px`, `0` OOB, `0` `ignore`/`unknown` overlaps (`IoU > 0.5`), `0` same-class duplicates (`IoU > 0.85`).
  - `batch_003_v3_coco.zip` (`sha256=9e211008aa1d1759a479da4c70ca001d3a44a153a7647585ab2c8afdee7f3603`): `200` images, `2,081` annotations (`box: 412, ignore: 19, pallet: 599, person: 1035, unknown: 16`). `0` `<8px`, `0` OOB, `0` `ignore`/`unknown` overlaps (`IoU > 0.5`), `0` same-class duplicates (`IoU > 0.85`).
  - `batch_004_v3_coco.zip` (`sha256=dd900e93cb9d57cd969cf187c921bd067bea8be9f77d646f79d9ecbda2cd217f`): `200` images, `1,582` annotations (`box: 552, ignore: 7, pallet: 552, person: 430, unknown: 41`). `0` `<8px`, `0` OOB, `0` `ignore`/`unknown` overlaps (`IoU > 0.5`), `0` same-class duplicates (`IoU > 0.85`).
- **Release Bundle v2 (`%TEMP%\frameflux-cvat-pilot\release_candidate_ml5_bundle_v2`):**
  - Archive `release_candidate_ml5_bundle_v2.zip`: `sha256=9e898e71c66150187df688b0343e463b4c1b30861284b7dc199fe44d895cc38b`.
  - `train` (`ann_sha256=77aa3f25fdb5f76db1277e41d467a4f63ea3e1c5ba8a77e5fc2c8d323e65bc62`): `1,400` images (`800` `grp_smartspaces_022`, `600` `grp_smartspaces_017`, `0` missing on disk), `9,898` annotations (`box: 2199, forklift: 1223, ignore: 106, pallet: 1797, pallet_truck: 600, person: 3848, unknown: 125`).
  - `valid` (`ann_sha256=b5000f95fdcbc91c7288a577b7fafefa8c9ba6de1eaeefb51d1b3329558e1a6c`): `12` images (`8` `grp_smartspaces_026_cam0`, `4` `grp_taltech_cam1`, `0` missing on disk), `99` annotations (`box: 16, forklift: 12, ignore: 16, pallet: 40, person: 15`; `pallet_truck: 0` disclosed in `validation_gap_note`).
  - **Hygiene & Isolation:** `0` `<8px` non-ignore/non-unknown boxes, `0` OOB boxes, `0` `ignore`/`unknown` overlaps (`IoU > 0.5`), `0` same-class duplicates (`IoU > 0.85`, resolving Wave 10's `f007314` duplicate), `0` `Warehouse_027` (`grp_smartspaces_027`) or `grp_smartspaces_025` frames in `train` or `valid`.
  - **Metadata Note:** `dataset_clearance.json` reflects `v2` (`train_annotation_count: 9898`, `person: 3848`, `wave11_revision: "release_candidate_ml5_bundle_v2"`, `human_reviewed_pallet_labels: false`, `human_reviewed_frames: 0`), whereas `review_ledger.json` inside the bundle directory still carries the prior Wave 10 `person: 3849` count and `batch_001..003` hashes (non-blocking for `_annotations.coco.json` training inputs).

### 3.2 Sampled Visual Checks (`wave11_overlays/`)

- **`f007314` Duplicate `person` Resolution (`f007314_v3_fixed.jpg`, `f007314_v3_fixed_crop.jpg`):**
  - Confirmed `id=1555` (`id=5186` in merged bundle), covering the full person from cap to feet, is retained, while `id=1558` (`id=5189`, which clipped the feet) was removed.
- **Duplicate Candidate Sheet (`all_26_dups_sheet.jpg`):**
  - Visually verified all `IoU 0.50..0.79` pairs are distinct overlapping pedestrians; only `b3 f007314 1555/1558 (0.86)` was a true duplicate and is now resolved.
- **`batch_001_002/` (`5` sampled frames) & `batch_003_004/` (`4` sampled frames):**
  - Inspected `b1_grp_smartspaces_022_Camera_0000_f000046.jpg`, `b1_..._f006900.jpg`, `b1_..._Camera_0001_f000138.jpg`, `b2_..._Camera_0001_f004370.jpg`, `b2_..._Camera_0002_f000184.jpg`, `b3_..._Camera_0003_f000092.jpg`, `b4_grp_smartspaces_017_Camera_0000_f000045.jpg`, `b4_grp_smartspaces_022_Camera_0003_f004416.jpg`, and `b4_..._f009154.jpg`.
  - Propagated `pallet` and `box` boxes align cleanly with rack bays; `0` propagation defects observed. Upstream SmartSpaces slivers through rack posts (`b1_..._f006900.jpg` `1182:person`, `b4_..._f009154.jpg` `1576:person`) and `1175:unknown` (`b2_..._f004370.jpg`) are preserved as upstream labels.
