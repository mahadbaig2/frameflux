# ML.6 Held-Out `K.1` Evaluation Run Specification

Status: **READY TO EXECUTE UPON `K.1` FOOTAGE & `ML.3` LABELS (`S3` remains OPEN)**
Base `origin/dev` SHA: `a3024e94df0c6a8fb407e2b206bae`
Contract Reference: [`docs/warehouse/milestones/ML.6-label-contract.md`](ML.6-label-contract.md) (`ml6_sequence_v1`)
Lineage Reference: [`docs/warehouse/milestones/OP.2.md`](OP.2.md)
Provenance Reference: [`docs/warehouse/milestones/OP.4.md`](OP.4.md) & [`ml/registry/detector_release.yaml`](../../../ml/registry/detector_release.yaml)

---

## 1. Scope & Strict Split Separation

This specification freezes the reproducible evaluation protocol for the first independent `K.1` held-out `test` group.
Per [`ML.6-label-contract.md`](ML.6-label-contract.md) and [`ml/datasets/manifests/splits.json`](../../../ml/datasets/manifests/splits.json), all outputs in [`benchmarks/warehouse_eval.py`](../../../benchmarks/warehouse_eval.py) are strictly separated by `split`:

1. `synthetic_mechanics` (`grp_synthetic_marker`): schema, PTS/UTC alignment, and metric math verification only.
2. `dev` / `dev_crop` (`grp_taltech_cam1`): exploratory tuning and diagnostics.
3. `val` (`grp_smartspaces_026_cam0`): validation diagnostics.
4. `test` (first independent `K.1` group, e.g. disjoint facility cameras from [`C-source-inventory.md`](C-source-inventory.md)): **held-out evaluation**, scored once after candidate freeze.

> **Exploratory / Benchmark-Only Quarantine (`warehouse-loco`):**
> `warehouse-loco` (`loco-3760e6c7dac8`, `AGPL-3.0`, SHA-256 `3760e6c7dac8016e6bbf3038487281282380d72f22660fc58a5b42329d4370f8`) is **strictly exploratory and benchmark-only**. It is quarantined from commercial distribution and must never be used as a distributable `S2`/`S3` candidate.

---

## 2. Manifest, Lineage, and Timestamp Linkage (`OP.2` Alignment)

The held-out manifest must conform to `ml6_sequence_v1` (`schema_version: 1`) and `OP.2` lineage rules:

- **Manifest & Split Revision:**
  - `schema_version`: `1`
  - `contract`: `"ml6_sequence_v1"`
  - `annotation_revision`: immutable string + digest (e.g., `"human-review-ml3-v1@<sha256_12>"`)
  - `split_manifest_version`: `"2.0.0"` (immutable bump of `ml/datasets/manifests/splits.json` adding `K.1` `test` `recording_groups` without altering existing `dev`/`val`/`synthetic_mechanics` assignments)
  - `split`: `"test"` with zero `recording_group` overlap across splits
- **Required Sequence Lineage IDs:**
  - `source_id`, `recording_id`, `epoch_id`: non-empty UUIDs matching `recordings` (`status == "ready"`)
  - `source_sha256`: 64-character hex SHA-256 of the source video file
  - `clock_quality`: `"declared_file_origin"` | `"synchronized_camera"` | `"synthetic_replay"` | `"receiver_estimate"` (never `"unknown"`)
- **Timestamp Linkage (exact integer microseconds):**
  - `capture_start_utc`: ISO-8601 UTC timestamp matching `Recording.capture_start`
  - `origin_pts_us`: segment origin PTS in microseconds
  - Every GT frame (`frames[]`), predicted frame (`predictions[recording_id].frames[]`), and event (`events[]`) must satisfy:
    - `source_pts_us == origin_pts_us + recording_offset_us` (accepting `pts_us` / `source_us` / `source_pts_us` and `offset_us` / `recording_offset_us`)
    - `0 <= recording_offset_us < duration_us`
    - `capture_at == capture_start_utc + timedelta(microseconds=recording_offset_us)` (accepting `capture_at` / `capture_at_utc`)
  - GT `frames[]` must have strictly increasing `frame_index` and `offset_us`.
- **Zone Geometry Linkage (`geometry_revision`):**
  - `zones[]` must declare unique `zone_id`, integer `revision >= 1`, and `geometry_sha256` matching D.2 `SourceZoneRevision`.
  - Every GT and predicted zone-crossing event (`object_entered_zone`, `object_exited_zone`, `object_crossed_line`) must carry `zone_id` (or `geometry_id`) and `geometry_revision` matching `zones[]`. Stale or mismatched `geometry_revision`s are rejected from TP and counted in `geometry_revision_mismatch_count`.
- **Excluded Intervals (`excluded_intervals[]`):**
  - `[{start_offset_us, end_offset_us, reason}]` with `start_offset_us < end_offset_us` (`"ambiguous_occlusion"`, `"corrupt_frame"`, `"privacy_mask"`, `"archive_gap"`).
  - Frames and events inside `excluded_intervals[]` (plus `"ignore"` labels and `visibility == "occluded_full"`) are masked from both FP and FN denominators.

---

## 3. Prediction Input Contract (`--predictions`)

Predictions JSON is keyed by `recording_id`:

```json
{
  "<recording_id>": {
    "detector_release_id": "frameflux-detector-baseline-v1",
    "tracker_config_hash": "d141b7cecb602441fd5791b0c3f72c2846336c66fef8a45b673a15157ab1e552",
    "frames": [
      {
        "frame_index": 0,
        "source_us": 5000000,
        "recording_offset_us": 0,
        "capture_at": "2026-12-21T00:00:00+00:00",
        "objects": [
          {"track_id": "1", "label": "forklift", "xyxy": [0.1, 0.2, 0.3, 0.4]}
        ]
      }
    ],
    "events": [
      {
        "event_id": "pred-ev-1",
        "event_type": "object_entered_zone",
        "object_class": "forklift",
        "geometry_id": "z-dock",
        "geometry_revision": 1,
        "source_us": 5200000,
        "recording_offset_us": 200000,
        "capture_at": "2026-12-21T00:00:00.200000+00:00"
      }
    ]
  }
}
```

---

## 4. Frozen Evaluation Settings & Provenance

| Setting / Provenance Field | Frozen Value | Source |
|---|---|---|
| `idf1_iou_threshold` | `0.50` | `benchmarks/warehouse_eval.py` (`evaluate_ml6_manifest`) |
| `HOTA_ALPHAS` | `0.05..0.95` (step `0.05`, 19 thresholds) | `benchmarks/warehouse_eval.py` (`HOTA_ALPHAS`) |
| `DEFAULT_EVENT_TOLERANCE_US` | `1_000_000` (`±1.0 s`) | `benchmarks/warehouse_eval.py` (`DEFAULT_EVENT_TOLERANCE_US`) |
| `TrackerConfig` (default) | `class_smoothing=False`, `track_activation_threshold=0.25`, `high_conf_det_threshold=0.30`, `minimum_consecutive_frames=1`, `lost_track_buffer=30`, `minimum_iou_threshold=0.30`, `trackers_version="2.7.1"` (`config_hash`: `d141b7cecb602441fd5791b0c3f72c2846336c66fef8a45b673a15157ab1e552`) | `vision/tracking/session_tracker.py` |
| `TrackerConfig` (class-smoothed) | `class_smoothing=True`, `class_smoothing_window=15`, `class_switch_margin=1.5` (`config_hash`: `8c23467655813779e24aac307381abd7aa72459885b9469dce68f17ced7c6530`) | `vision/tracking/session_tracker.py` |
| `detector_release_id` | `"frameflux-detector-baseline-v1"` (or frozen `ML.5` release ID once `S2` closes) | `ml/registry/detector_release.yaml`, `vision/detection/release.py` |
| Validation checks | Rejects/flags missing lineage IDs, missing predictions, invalid taxonomy/boxes/clock_quality/timestamps, split overlaps, and duplicate `recording_id` / `pred_frame` offset / `zone_id` / `event_id` | `benchmarks/warehouse_eval.py`, `vision/tests/test_warehouse_eval.py` |

---

## 5. Exact Ready Command & Exact Missing Input

### Exact Ready Command

```bash
python benchmarks/warehouse_eval.py --ml6-manifest ml/datasets/labels/k1_heldout_test_v1.json --predictions reports/ML.6/k1_heldout_predictions.json --splits ml/datasets/manifests/splits.json --taxonomy ml/configs/taxonomy.yaml --out reports/ML.6/k1_heldout_eval_report.json
```

### Exact Missing Input (Gate Status)

1. **`K.1` independent camera footage:** Disjoint facility clips acquired, SHA-256 pinned, and frozen into `ml/datasets/manifests/splits.json` (`v2.0.0`, `test` split; currently `0` recordings).
2. **Reviewed `ml6_sequence_v1` labels + predictions:** Human-reviewed dense trajectory and zone-crossing labels at `ml/datasets/labels/k1_heldout_test_v1.json`, plus candidate predictions at `reports/ML.6/k1_heldout_predictions.json`.
