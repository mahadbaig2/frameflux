# Wave 10 Warehouse QA Audit Report

- **QA Reviewer:** `subagent-dqa`
- **Audit Date (UTC):** `2026-12-30`
- **Baseline Branch / SHA:** `origin/dev` (`1872f3319f073b712921a2f3079e831f1d48987e`)
- **Machine-Readable Ledger:** [`reports/QA/wave10_review_ledger.json`](../../../reports/QA/wave10_review_ledger.json)
- **Human Sign-Off Status:** `reviewed: false`, `human_reviewed: false`, `human_reviewed_pallet_labels: false`, `human_reviewed_frames: 0` (`splits.json` remains `v1.0.0`, unfrozen; `K.1`/`ML.6` official held-out scoring remains **pending**).

---

## 1. Executive Summary

| Stream | Author | Wave 10 Audit Scope | `human_reviewed` | `Warehouse_027` Isolation |
|---|---|---|---|---|
| `K.1` Held-Out `Warehouse_027` | `subagent-dqa` | Independent programmatic re-validation of `k1_warehouse027_agent_reviewed_v1.json` (`300` frames, `geometry_revision=1`, timestamps, track continuity, `48s` exclusions), `validate_k1_heldout_inputs.py`, and freeze/ML.6 runbook | `false` (`0` frames) | **Held-out only (`test` split)** |
| `ML.5` Train/Val Propagation & Release Bundle | `subagent-c` | Independent programmatic + visual audit of `release_candidate_ml5_bundle_v1` (`1,400` train / `12` valid) and `8` `wave10_post_overlays/` samples | `false` (`0` frames) | **Verified (`0` in train/val)** |

---

## 2. `Warehouse_027` (`K.1` / `ML.6`) Independent Validation & Freeze Procedure

### 2.1 Independent Validation of `k1_warehouse027_agent_reviewed_v1.json`

- **Packet Audited:** `%TEMP%\frameflux-cvat-pilot\exploratory_k1_packet\k1_warehouse027_agent_reviewed_v1.json`
  - `schema_version`: `1`
  - `contract`: `"ml6_sequence_v1"`
  - `annotation_revision`: `"agent-review-ml3-v1@wave7"`
  - `taxonomy_ref`: `"ml/configs/taxonomy.yaml"`
  - `reviewed`: `false`, `agent_reviewed`: `true`, `human_reviewed`: `false`, `review_status`: `"pending_human_review"`
- **Per-Sequence Programmatic Verification (`300` frames total):**
  - `Camera_0000` (`22222222-2222-4222-8222-222222220270`):
    - `150` frames (`149` `covered`, `1` `excluded` at `frame_index=1440` / `recording_offset_us=48000000` / `2026-12-24T00:00:48+00:00`, `0` `gap`).
    - `excluded_intervals`: `[{"start_offset_us": 47950000, "end_offset_us": 48050000, "reason": "ambiguous_occlusion"}]`.
    - Monotonic `source_pts_us` (`0` gaps in sequence order) and exact `recording_offset_us == source_pts_us - origin_pts_us` (`origin_pts_us=0`) across all `150` frames.
    - `10` tracks, `1,403` boxes (`person: 807`, `pallet: 298`, `box: 149`, `ignore: 149`; `visible: 1379`, `ambiguous: 24`), all with continuous `12`-frame steps (or `24`-frame step across the single `1440` / `48s` excluded frame).
    - `1` zone (`z-camera_0000-aisle`, `revision=1`) and `1` event (`ev-k1-1`, `object_entered_zone`, `geometry_revision=1`, `recording_offset_us=19200000`, `2026-12-24T00:00:19.200000+00:00`).
  - `Camera_0001` (`22222222-2222-4222-8222-222222220271`):
    - `150` frames (`149` `covered`, `1` `excluded` at `frame_index=1440` / `recording_offset_us=48000000` / `2026-12-24T00:00:48+00:00`, `0` `gap`).
    - `excluded_intervals`: `[{"start_offset_us": 47950000, "end_offset_us": 48050000, "reason": "ambiguous_occlusion"}]`.
    - Monotonic `source_pts_us` and exact `recording_offset_us == source_pts_us - origin_pts_us` (`origin_pts_us=0`) across all `150` frames.
    - `5` tracks, `657` boxes (`person: 359`, `ignore: 298`; `visible: 596`, `occluded: 61`), continuous `12`-frame steps (`wh027-c1-person-yellow` `0..720`, all others `0..1788` with `24`-frame step across `1440`).
    - `1` zone (`z-camera_0001-aisle`, `revision=1`) and `0` events.
- **Preserved Open Cases from CVAT Job #3 (Verified in Packet & Prior Visual Audit; Live CVAT Offline During This Check):**
  1. `wh027-c0-person-whitehoodie` / `ev-k1-1`: enters `z-camera_0000-aisle` at `19,200,000 us` (`geometry_revision=1`).
  2. `wh027-c0-person-greyhoodie`: `count=96` (`432..1584`), bottom edge-cropped in Job #3 frames `3..4`, preserving `visibility="ambiguous"` (`24` boxes) rather than fabricating ground-contact certainty.
  3. `wh027-c1-person-yellow`: `count=61` (`0..720`), partially occluded behind cart `H.52` / pillar in Job #3 frames `12..17`, preserving `visibility="occluded"` (`61` boxes).
  4. `Camera_0001` background persons (Job #3 frames `12, 16, 17`): unboxed background persons preserved as an explicit human-attestation item without mutating held-out labels.
  5. `48s` exclusions (`frame_index=1440` on both cameras): `excluded_intervals` (`47950000..48050000`, `ambiguous_occlusion`) preserved.
  - *Note & Startup Action:* Live CVAT (`http://127.0.0.1:8080`) returned `ConnectionRefusedError` because the Docker Desktop daemon (`//./pipe/dockerDesktopLinuxEngine`) stopped after initial startup. Before live CVAT human review or live SDK roundtrip, start Docker Desktop (`Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"`), wait for `docker info` to succeed, and ensure the CVAT Compose stack is up and serving `http://127.0.0.1:8080`. Offline inspection of `job3_extracted_v2/annotations.xml` (`15` tracks, `geometry_revision=1`, `wh027-c0-person-whitehoodie` `object_entered_zone` on `z-camera_0000-aisle`, `wh027-c0-person-greyhoodie` `ambiguous`, `wh027-c1-person-yellow` `occluded`) and `k1_warehouse027_agent_reviewed_v1.json` confirmed full consistency.
- **`validate_k1_heldout_inputs.py` Output:**
  - `ready_for_heldout_run`: `false`
  - `missing_inputs`: `["reports/ML.6/k1_heldout_predictions.json (not provided)"]`
  - `manifest_validation`: `valid: false`, `sequence_count: 2`, `error_count: 3` — **only** the 3 expected `unreviewed_annotations` gates (`manifest`, `22222222-2222-4222-8222-222222220270`, `22222222-2222-4222-8222-222222220271` all have `reviewed=false`). `0` schema, timestamp, lineage, split-isolation, taxonomy, or `geometry_sha256` errors.
  - `detector_readiness` (`--candidate-section opt_in_candidate`): `ready: true`, `valid: true`, `release_id: "frameflux-detector-baseline-v1"`, `model_id: "roboflow:rfdetr-nano"`, `error_count: 0`, `weights_cache_blob` checksum verified (`479d018567c73d71db16690379d68567b0a70428769020a05481ef96fb595f8d`).

### 2.2 Official Review, Freeze & Held-Out `K.1` / `ML.6` Execution Procedure

Per `FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md` §§19–20, `docs/warehouse/milestones/ML.6-heldout-run-spec.md`, and `scripts/warehouse/validate_k1_heldout_inputs.py`, official `K.1`/`ML.6` held-out scoring **must remain pending** until all four prerequisites below are satisfied:

1. **Human Review & Attestation of `Warehouse_027` (`ML.3` / `K.1`):**
   - A qualified human reviewer inspects CVAT Task #5 / Job #3 and the `300`-frame packet, resolves the 5 open items (`Camera_0001` background persons, `greyhoodie` `ambiguous`, `yellow` `occluded`, `whitehoodie` `ev-k1-1`, `48s` `ambiguous_occlusion` exclusions), sets `reviewed: true` on the packet and both sequences, updates `annotation_revision` to an immutable human-reviewed digest (e.g. `human-review-ml3-v1@<sha256_12>`), and commits the frozen manifest to `ml/datasets/labels/k1_heldout_test_v1.json`.
2. **Immutable Split Freeze (`ml/datasets/manifests/splits.json` `v2.0.0`):**
   - Bump `split_manifest_version` from `"1.0.0"` to `"2.0.0"`, adding `grp_smartspaces_027` (`smartspaces-warehouse-027-camera_0000`, `smartspaces-warehouse-027-camera_0001`) to `splits.test` while keeping all existing `dev`, `val`, and `synthetic_mechanics` assignments unchanged (`0` overlap, `0` CT2.5 sibling leakage, `0` `Warehouse_026` companion leakage).
3. **Release-Eligible Detector Candidate Freeze (`S2` / `OP.3`):**
   - Complete human-reviewed `ML.5` training (`human_reviewed_pallet_labels=true`), pass `val` quality/latency gates (`benchmarks/warehouse_detector_compare.py` / ONNX parity), and register the non-quarantined, `Apache-2.0`/`MIT` release candidate in `ml/registry/detector_release.yaml` with `release_id` matching `^frameflux-detector-[a-z0-9._-]+$` and verified SHA-256 artifact checksums.
4. **Single-Shot Prediction Generation & `ML.6` Evaluation:**
   - Run the frozen detector + ByteTrack (`TrackerConfig`) once on the frozen `Warehouse_027` `Camera_0000` and `Camera_0001` sequences to emit `reports/ML.6/k1_heldout_predictions.json`, then validate and score:

```powershell
# 1. Pre-flight held-out input & detector readiness gate (must exit 0 with --require-ready)
python scripts/warehouse/validate_k1_heldout_inputs.py `
  --manifest ml/datasets/labels/k1_heldout_test_v1.json `
  --predictions reports/ML.6/k1_heldout_predictions.json `
  --splits ml/datasets/manifests/splits.json `
  --taxonomy ml/configs/taxonomy.yaml `
  --detector-release ml/registry/detector_release.yaml `
  --candidate-section champion `
  --require-ready `
  --out reports/ML.6/k1_readiness_report.json

# 2. Official ML.6 / K.1 single-shot held-out evaluation (IDF1@0.50, HOTA 0.05..0.95, ±1.0s events)
python benchmarks/warehouse_eval.py `
  --ml6-manifest ml/datasets/labels/k1_heldout_test_v1.json `
  --predictions reports/ML.6/k1_heldout_predictions.json `
  --splits ml/datasets/manifests/splits.json `
  --taxonomy ml/configs/taxonomy.yaml `
  --out reports/ML.6/k1_heldout_eval_report.json
```

*(Note: Detector comparison on `val` prior to `S2` freeze uses `PYTHONPATH=. python benchmarks/warehouse_detector_compare.py ...` from the backend-enabled environment.)*

### 2.3 Expected `reports/ML.6/k1_heldout_predictions.json` Format

Keyed by `recording_id` (`"22222222-2222-4222-8222-222222220270"` and `"22222222-2222-4222-8222-222222220271"`), validated by `validate_detector_readiness()` and `evaluate_ml6_manifest()`:

```json
{
  "22222222-2222-4222-8222-222222220270": {
    "detector_release_id": "frameflux-detector-<release>",
    "tracker_config_hash": "<64-char-hex-sha256>",
    "frames": [
      {
        "frame_index": 0,
        "source_us": 0,
        "recording_offset_us": 0,
        "capture_at": "2026-12-24T00:00:00+00:00",
        "objects": [
          {
            "track_id": "1",
            "label": "pallet",
            "xyxy": [0.10, 0.20, 0.30, 0.40]
          }
        ]
      }
    ],
    "events": [
      {
        "event_id": "pred-ev-1",
        "event_type": "object_entered_zone",
        "object_class": "person",
        "geometry_id": "z-camera_0000-aisle",
        "geometry_revision": 1,
        "source_us": 19200000,
        "recording_offset_us": 19200000,
        "capture_at": "2026-12-24T00:00:19.200000+00:00"
      }
    ]
  }
}
```

---

## 3. Independent Audit of Subagent C's Wave 10 Propagation & Release Bundle (`ML.5`)

- **Bundle Audited:** `C:\Users\DELL\AppData\Local\Temp\frameflux-cvat-pilot\release_candidate_ml5_bundle_v1`
- **Archive:** `C:\Users\DELL\AppData\Local\Temp\frameflux-cvat-pilot\release_candidate_ml5_bundle_v1.zip` (`sha256=1b3bda4a7c34ac78b5a09568da24ae395506346e1ada50588c3cbfbe3a3e2e0`)
- **Programmatic Verification:**
  - `train`: `1,400` images (`800` `grp_smartspaces_022`, `600` `grp_smartspaces_017`, `0` missing on disk), `9,899` annotations (`person: 3849`, `box: 2199`, `pallet: 1797`, `forklift: 1223`, `pallet_truck: 600`, `unknown: 125`, `ignore: 106`), `ann_sha256=f079fdbd6f0ef079deba85e3bc84597d3278161b01b41eb6a6bcbf78534064fa`.
  - `valid`: `12` images (`8` `grp_smartspaces_026_cam0`, `4` full-frame `grp_taltech_cam1` `Camera1.mp4`, `0` `aisle-close.mp4`, `0` missing on disk), `99` annotations (`pallet: 40`, `box: 16`, `ignore: 16`, `person: 15`, `forklift: 12`; `pallet_truck: 0` disclosed in `validation_gap_note`), `ann_sha256=b5000f95fdcbc91c7288a577b7fafefa8c9ba6de1eaeefb51d1b3329558e1a6c`.
  - **Box Quality & `ignore`/`unknown` Hygiene:** `0` `<8 px` non-ignore/non-unknown boxes, `0` out-of-bounds boxes, and `0` `ignore`/`unknown` overlaps (`IoU > 0.5`) with positive boxes in either `train` or `valid`.
  - **Camera-Group Separation:** `0` train/val group overlap, `0` `Warehouse_027` (`grp_smartspaces_027`), and `0` `grp_smartspaces_025` frames in `train` or `valid`.
  - **Duplicate Check:** `0` duplicates in `valid`; `1` minor upstream `person` duplicate (`IoU = 0.863`, `id=5186` `[1172.0, 173.0, 46.0, 139.0]` vs `id=5189` `[1172.0, 170.0, 47.0, 128.0]`) in `grp_smartspaces_022_Camera_0002_f007314.jpg` (visually confirmed single person in white uniform; `0` pallet/box propagation duplicates; flagged for human-review cleanup).
- **Visual QA Scope (`8` overlays in `wave10_post_overlays/` + `f007314.jpg`):**
  - `grp_smartspaces_022_Camera_0000_f009154.jpg`, `Camera_0001_f009216.jpg`, `Camera_0002_f009154.jpg`, `Camera_0003_f009154.jpg`: verified propagated `pallet` and `box` boxes align with rack bays, `ignore` boxes are removed where propagated, and moving persons/forklifts are cleanly boxed without false pallet occlusion.
  - `grp_taltech_cam1_Camera1_f000480.jpg`, `f000840.jpg`, `f001018.jpg`, `f001080.jpg`: verified full-frame `1920x1080` `pallet`, `forklift`, `person` (operator), and `ignore` rack-bay masks (including carried pallet on `f001018.jpg` and `f001080.jpg`).
- **Truthful Provenance:** `human_reviewed_pallet_labels: false`, `human_reviewed_frames: 0` (`Warehouse_022`: `25` `visually_checked_frames`, `775` `propagated_uninspected_frames`; `valid`: `12` `visually_checked_frames`).
