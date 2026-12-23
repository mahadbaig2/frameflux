# ML.6 Label Contract for Track B — Dense Trajectory & Zone-Event Evaluation

Status: **CONTRACT READY FOR TRACK B (`work/warehouse-d-s3-prep`; `S3` remains OPEN pending ML.3 labels, OP.3, and S1/S2)**
Baseline `origin/dev` SHA: `0aa54bcf83417ab68e48a26625926070f7ae4131`
Taxonomy Reference: `ml/configs/taxonomy.yaml` (`schema_version=1`, `ML.2`)
Split Manifest Reference: `ml/datasets/manifests/splits.json` (`v1.0.0`)

---

## 1. Purpose & Reporting Separation

`benchmarks/warehouse_reference.json` currently contains `9` sparse keyframes (`22` instances) across `622` sampled frames, which cannot support IDF1, HOTA, or `+/- 1 s` event precision/recall denominators. This contract defines the dense annotation schema Track B / `ML.3` must produce so `ML.6` can score tracking and temporal events without label leakage or timestamp ambiguity.

All `ML.6` reports must strictly separate:
1. **Fixture / Schema Verification:** Synthetic mechanics (`synthetic-timestamp-marker`, unit tests) verifying schema, PTS/UTC alignment, and metric math.
2. **Exploratory `dev` / `dev_crop` / `val` Results:** Threshold tuning and diagnostics on `taltech-camera1`, `taltech-aisle-close-crop`, and `smartspaces-warehouse-026-cam0`.
3. **Independent Held-Out `test` Evaluation:** Frozen `K.1` multi-camera test split (currently `0` recordings; scored once after candidate freeze).

---

## 2. Dense Sequence & Event Label Schema (`ml6_sequence_v1`)

### 2.1 Top-Level & Recording Header
- `schema_version`: `1`
- `annotation_revision`: immutable string + digest (e.g. `"cvat-ml3-v1@<sha256_12>"`)
- `split`: `"dev"` | `"dev_crop"` | `"val"` | `"test"` (must match `splits.json` with zero `recording_group` overlap across splits)
- `source_id`, `recording_id`, `epoch_id`: UUIDs matching `recordings` (`status == "ready"`)
- `clock_quality`: `"declared_file_origin"` | `"synchronized_camera"` | `"synthetic_replay"` | `"receiver_estimate"` (never `"unknown"` for temporal ground truth)
- `capture_start_utc`: ISO-8601 UTC timestamp matching `Recording.capture_start`
- `duration_us`, `fps`, `width`, `height`
- `zones`: list of `{zone_id, revision, geometry_sha256}` referencing D.2 `SourceZoneRevision`

### 2.2 Per-Frame Trajectory Labels (`frames[]`)
- `frame_index`: `int >= 0`, strictly increasing
- `pts_us`: exact integer microseconds (`round(Fraction(pts) * time_base * 1_000_000)`)
- `offset_us`: segment-local `[0, duration_us)` matching `pts_us - origin_pts_us`
- `capture_at_utc`: must equal `capture_start_utc + timedelta(microseconds=offset_us)`
- `coverage_state`: `"covered"` | `"gap"` | `"excluded"`
- `annotations[]`:
  - `track_id`: stable string/int ID within `(source_id, epoch_id)` (never reused across epochs or distinct objects)
  - `label`: canonical class from `ml/configs/taxonomy.yaml` (`forklift`, `pallet`, `pallet_truck`, `box`, `container`, `stillage`, `person`, `truck`, `van`, `trolley`, or `"ignore"`)
  - `bbox_xyxy`: `[x1, y1, x2, y2]` normalized `[0, 1]` upright, `x1 < x2`, `y1 < y2`
  - `visibility`: `"visible"` | `"partially_occluded"` | `"occluded"` | `"edge_cropped"`

### 2.3 Occlusion, Missing-Visibility & Excluded Intervals
- **Known-identity occlusion:** Retain `track_id` with `visibility: "occluded"` if box is annotated, or place ambiguous re-identification intervals in `excluded_intervals[]`.
- **`excluded_intervals[]`:** `[{start_offset_us, end_offset_us, reason}]` (`"ambiguous_occlusion"`, `"corrupt_frame"`, `"privacy_mask"`, `"archive_gap"`). Masked from both FP and FN denominators in IDF1/HOTA and event P/R.

### 2.4 Zone Enter / Exit Ground-Truth Events (`events[]`)
- `event_id`, `event_type` (`"object_entered_zone"` | `"object_exited_zone"`), `track_id`, `object_class`, `zone_id`, `geometry_revision`, `offset_us`, `capture_at_utc`, `tolerance_us` (`1_000_000` = `+/- 1.0 s`), `initial_occupancy: bool` (`True` if track starts inside zone -> excluded from `object_entered_zone` TP denominator).

---

## 3. Minimal Valid Example & Rejection Checks

```json
{
  "schema_version": 1,
  "annotation_revision": "cvat-ml3-v1@a1b2c3d4e5f6",
  "split": "val",
  "recording_group": "grp_smartspaces_026_cam0",
  "source_id": "11111111-1111-4111-8111-111111111111",
  "recording_id": "22222222-2222-4222-8222-222222222222",
  "epoch_id": "33333333-3333-4333-8333-333333333333",
  "clock_quality": "declared_file_origin",
  "capture_start_utc": "2026-12-21T00:00:00+00:00",
  "duration_us": 4000000,
  "fps": 5.0,
  "width": 1920,
  "height": 1080,
  "zones": [{"zone_id": "z-dock", "revision": 1, "geometry_sha256": "deadbeef..."}],
  "excluded_intervals": [],
  "frames": [
    {
      "frame_index": 0, "pts_us": 0, "offset_us": 0,
      "capture_at_utc": "2026-12-21T00:00:00+00:00", "coverage_state": "covered",
      "annotations": [{"track_id": "gt-1", "label": "forklift", "bbox_xyxy": [0.1, 0.4, 0.2, 0.6], "visibility": "visible"}]
    },
    {
      "frame_index": 1, "pts_us": 200000, "offset_us": 200000,
      "capture_at_utc": "2026-12-21T00:00:00.200000+00:00", "coverage_state": "covered",
      "annotations": [{"track_id": "gt-1", "label": "forklift", "bbox_xyxy": [0.35, 0.4, 0.45, 0.6], "visibility": "visible"}]
    }
  ],
  "events": [
    {
      "event_id": "ev-1", "event_type": "object_entered_zone", "track_id": "gt-1",
      "object_class": "forklift", "zone_id": "z-dock", "geometry_revision": 1,
      "offset_us": 200000, "capture_at_utc": "2026-12-21T00:00:00.200000+00:00",
      "tolerance_us": 1000000, "initial_occupancy": false
    }
  ]
}
```

### Mandatory Rejection Checks (Before Scoring)
1. **Timestamp consistency:** Reject if `capture_at_utc != capture_start_utc + timedelta(microseconds=offset_us)` or `offset_us` is outside `[0, duration_us)` or non-monotonic.
2. **Geometry linkage:** Reject if any `events[].zone_id` / `geometry_revision` is missing from `zones[]` or does not match D.2 `SourceZoneRevision`.
3. **Taxonomy & boxes:** Reject labels outside `ml/configs/taxonomy.yaml` (`canonical_classes` + `"ignore"`) or invalid boxes (`x1 >= x2` or outside `[0, 1]`).
4. **Split isolation:** Reject any `recording_group` present in more than one split in `ml/datasets/manifests/splits.json`.

---

## 4. Metric Definitions (`IDF1`, `HOTA`, `+/- 1 s` Event P/R)

- **IDF1 / HOTA:** Computed over dense `covered` frames (excluding `"ignore"` regions and `excluded_intervals[]`) using `TrackEval` (or parity-checked Hungarian trajectory matching) at `IoU >= 0.5` (and HOTA alpha sweep `0.05..0.95`). Report per-clip `IDTP`, `IDFP`, `IDFN`, `IDSW`, `Frag`, `IDF1`, and `HOTA`.
- **`+/- 1 s` Event Precision / Recall:** One-to-one bipartite matching between predicted `TemporalEvent`s and GT `events[]` with `initial_occupancy == false`, requiring exact `(event_type, zone_id, geometry_revision, object_class)` and `|pred.confirmation_us - gt.offset_us| <= 1_000_000`. Report `TP`, `FP`, `FN`, `Precision`, `Recall`, and `p50`/`p95` signed timestamp error (ms).

---

### 4.3 Existing Evaluation Entry Point & Dense Scoring Plan

- **Existing entry point:** [`benchmarks/warehouse_eval.py`](../../../benchmarks/warehouse_eval.py) (`main()`, `--reference`, `--model`, `--no-class-smoothing`, `--out`).
- **Current capability:** Replays approved reference clips (`benchmarks/warehouse_reference.json`) through `VisionEngine`, computes `spatial_matches`, `correct_class_matches`, `total_class_flips_across_tracks`, and `total_id_switches_on_refs` via `evaluate_recording()`, and writes a JSON report.
- **Planned dense `ML.6` extension (once `ML.3` dense labels + `S1`/`S2` land):**
  1. Load `ml6_sequence_v1` JSON manifests (validating `split` separation: `dev`/`val` vs held-out `test`, `zone_geometry_revision` matching, and `capture_at_utc`/`frame_pts_us` linkage).
  2. Feed dense per-frame `trajectory_id` + `bbox_xyxy` ground truth (excluding `excluded_intervals` and `visibility == "occluded_full"`) into `IDF1` (Hungarian global min-cost matching over `IoU >= 0.50`) and `HOTA` (`DetA`, `AssA`, `LocA` averaged over `alpha = 0.05..0.95` step `0.05`) alongside `id_switches` and fragmentation.
  3. Feed `zone_events` (`object_entered_zone` / `object_exited_zone` with `zone_id` and `zone_geometry_revision`) into greedy one-to-one matching against emitted `TemporalEvent` rows within `|pred_capture_at - gt_capture_at_utc| <= 1_000_000 us` (`±1 s`), reporting event precision, recall, and median/p95 confirmation latency.
  4. Keep fixture/contract validation (`vision/tests/`) strictly separate from `dev`/`val` exploratory scores and independent `K.1` held-out `test` evaluation.

## 5. S3 Acceptance Matrix & Handoff

| Criterion | Status Today | Dependency / Blocker |
|---|---|---|
| `D.1`–`D.4` unit, synthetic marker, zone revision, provenance, and `SKU47` regressions | **Testable & Passing today** (`D.1`–`D.4` merged on `dev`) | None |
| `OP.4` `tracker_config_hash` + `rule_revision` on `VisualObservation` / `TemporalEvent` | **Design ready** (`OP.4-provenance-design.md`) | Implementation run after J.1/S3 migration order confirmed; `detector_release_id` awaits `OP.3` |
| `ML.6` dense `IDF1` / `HOTA` & `+/- 1 s` event P/R on real footage | **Blocked** | `ML.3` dense labels + `S1` (video truth) + `S2` (detector) + `K.1` held-out cameras |
| `S3` Perception Gate | **Remains OPEN** | `ML.6`, `OP.4`, `S1`, `S2` |

- **Agreed File Ownership (Next Implementation Step):** Track B / `ML.3` owns producing `ml6_sequence_v1` labels on approved `ready` `Recording`s; Track D / `OP.4` owns adding `tracker_config_hash` + `rule_revision` to `StreamSession`, `TemporalEvent`, and `VisualObservation` once migration order with `J.1` (`j1a2b3c4d5e6`) is confirmed.
- **Proposed First Implementation Step:** Add `TrackerConfig.config_hash()` in `vision/tracking/session_tracker.py` and the additive OP.4 Alembic migration on top of the verified `alembic heads` (`e4a2b9d1c603` or `j1a2b3c4d5e6`), accompanied by the two-config replay acceptance test.
