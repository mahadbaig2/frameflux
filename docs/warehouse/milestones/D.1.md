# Milestone D.1 — Verify Tracking Across Frames, Gaps, and Restarts (`D.1`)

Status: **PASSED (`work/warehouse-d1`; tracker defaults retained; ready for `D.2` and `D.3`)**
Base `origin/dev` SHA: `dc182e8210eaa082eab623aef2a281aebca5012b` (PR #3 merge of `work/warehouse-integration-3`, including `B.4` and `C.3`)
Work branch: `work/warehouse-d1`
Environment: Windows (`win32`), Python `3.12.16`, `trackers==2.7.1`, `supervision==0.33.3`, `opencv-python==4.12.0.88`, `onnxruntime==1.32.0`, `pytest==9.2.0`, `ruff`.

> **Evidence Scope:** Per `ml/datasets/manifests/splits.json` (`v1.0.0`, `held_out_test_shortfall: true`), the held-out `test` split remains empty (`0` recordings) and untouched. All replay measurements below are **development (`dev`, `dev_crop`) and validation (`val`) evidence only**.

---

## 1. End-to-End Trace & Operational Contract

### 1.1 Pipeline Dataflow

1. **Detector (`DetectorAdapter.predict` -> `RawPredictions`):** Returns pixel-space `xyxy_px` (`float32 (N, 4)` in upright source pixels), `confidences` (`float32 (N,)`), `class_ids` (`int64 (N,)`), and `labels` (`list[str]`).
2. **Association (`SessionTracker.update` -> `trackers.ByteTrackTracker` v`2.7.1`):** Converts `RawPredictions` to `sv.Detections` in **pixel coordinates** and calls `self._tracker.update(sv_dets)` (always called even for valid blank frames; never called for skipped/dropped/failed frames).
3. **Normalization & Display Filtering (`vision.processing.normalize_boxes`):** Tracked boxes are normalized to `[0, 1]` upright source coordinates and filtered by `score >= display_threshold` (`0.50` default in `VisionEngine`, `0.30` default in `SessionTracker.update`, `0.25`/`0.18` in `warehouse_eval.py`). Unassigned ByteTrack detections (`tracker_id < 0`) map to `track_id=None`.
4. **Class Smoothing (`SessionTracker._resolve_class_id`):** When `TrackerConfig.class_smoothing=True`, maintains a per-track `deque(maxlen=15)` of `(class_id, confidence)` pairs. Switches the stabilized class only when a candidate class has `count >= 2` and `sum_conf(candidate) >= sum_conf(current) * 1.5` (`class_switch_margin`).
5. **Temporal Event Processing (`TemporalEventEngine.update`):** Evaluates coverage gaps, track confirmation (`tentative -> visible`), occlusion bridging (`visible -> missing -> visible`), visibility loss (`missing -> lost`), zone enter/exit, and line crossings using integer microseconds (`source_us`). Detections with `track_id=None` are skipped.
6. **Worker Ingestion & Persistence (`SessionManager` in `backend/app/streams/worker.py`):** Enforces monotonic `source_us` per epoch (`submit_packet` / `submit_frame` / `process_frame_sync`), resets `VisionEngine` on `epoch_id` change, and persists `TemporalEventContract` rows keyed by `idempotency_key = "{session_id}:r{rule_revision}:{track_id}:{geometry_id}:{event_type}:{seq}"`.

### 1.2 Documented Parameters, Units & Policies (Defaults Retained)

| Component | Parameter | Default Value | Units / Semantics |
|---|---|---|---|
| `SessionManager` / Replay | `target_fps` / step | `5.0` Hz (`0.2` s) | `200,000` µs nominal interval between analyzed frames |
| `TrackerConfig` | `track_activation_threshold` | `0.25` | Detection confidence threshold for track activation |
| `TrackerConfig` | `high_conf_det_threshold` | `0.30` | ByteTrack high-confidence first-stage association threshold |
| `TrackerConfig` | `minimum_consecutive_frames` | `1` | Passed to `ByteTrackTracker` (see §2 for `2.7.1` initial-frame behavior) |
| `TrackerConfig` | `lost_track_buffer` | `30` | Update steps (`frame_rate=30.0` default -> `30` updates = `6.0` s at `5` Hz) |
| `TrackerConfig` | `minimum_iou_threshold` | `0.30` | IoU threshold for ByteTrack box association |
| `TrackerConfig` | `class_smoothing` | `False` (`True` for `warehouse-loco`) | Model-conditional default in `VisionEngine.from_model_id` |
| `TrackerConfig` | `class_smoothing_window` / `class_switch_margin` | `15` / `1.5` | Samples / confidence-sum ratio required to switch stabilized label |
| `TemporalRuleConfig` | `rule_revision` | `1` | Integer rule version embedded in `idempotency_key` |
| `TemporalRuleConfig` | `min_confirm_hits` / `confirm_window_us` | `2` / `600_000` | Hits within `600` ms (`source_us`) to emit `object_appeared` |
| `TemporalRuleConfig` | `loss_timeout_us` | `2_000_000` | `2.0` s (`source_us`) without observation -> `object_visibility_lost` |
| `TemporalRuleConfig` | `gap_threshold_us` | `1_500_000` | `1.5` s (`source_us`) between analyzed frames -> `coverage_interrupted` |
| `TemporalRuleConfig` | `zone_cooldown_us` / `line_cooldown_us` | `2_000_000` / `1_500_000` | Per-track per-geometry re-trigger cooldown (`source_us`) |

- **Analyzed empty frame vs. missing coverage:** A valid blank frame (`dt <= 1,500,000` µs) calls `SessionTracker.update(empty)` (advancing `_step` and ByteTrack's `lost_track_buffer`) and transitions active tracks in `TemporalEventEngine` to `missing` without `coverage_interrupted`. A frame gap `> 1,500,000` µs (or `close_session()` on stop/reconnect) does **not** advance ByteTrack for unanalyzed time; `TemporalEventEngine` emits `coverage_interrupted` (`coverage_status="interrupted"`, `gap_flag=True`) and clears active tracks without emitting `object_exited_zone` or `object_visibility_lost`.
- **Duplicate / out-of-order frames:** Rejected at `SessionManager.submit_packet` / `submit_frame` / `process_frame_sync` when `source_us <= managed.last_source_us` (`{"accepted": False, "reason": "out_of_order_or_duplicate"}`, `skipped_frames += 1`).
- **Epoch reset:** On `epoch_id` change in `SessionManager.submit_packet` (or `VisionEngine.reset_session`), `close_session` emits `coverage_interrupted` (`reason="session_closed"`), `SessionTracker.reset(new_session_id)` rebuilds `ByteTrackTracker` and clears `_class_names`, `_class_history`, `_stable_class`, `_last_seen_step`, and `_step=0`, and a new `TemporalEventEngine` is initialized under the new `session_id`.

---

## 2. Observed Failures & Tracker Characterization

1. **`ByteTrackTracker` (`trackers==2.7.1`) initial-frame `tracker_id=-1`:** Even with `minimum_consecutive_frames=1`, `ByteTrackTracker` returns `tracker_id=-1` (`track_id=None` in `SessionTracker`) on the initial detection frame `f0` of every new tracklet, and assigns `0`-indexed IDs (`"0"`, `"1"`, ...) starting on `f1`. Because `TemporalEventEngine` skips `track_id=None`, `min_confirm_hits=2` requires `3` consecutive frames (`f0` unassigned, `f1` tentative, `f2` `object_appeared`), and isolated single-frame detections (e.g., `sim_pallet_1` under `mobilenet-ssd` in `aisle-close-crop`) remain untracked (`track_id=None`).
2. **ByteTrack `lost_track_buffer` (`6.0` s at `5` Hz) vs. `TemporalRuleConfig.loss_timeout_us` (`2.0` s):** `SessionTracker._build_tracker()` does not pass `frame_rate`, so `ByteTrackTracker` uses `frame_rate=30.0` (`maximum_frames_without_update=30` updates = `6.0` s at `5` Hz). `TemporalEventEngine` retires a track as `object_visibility_lost` after `2.0` s, while ByteTrack can re-associate the same `track_id` if the object reappears between `2.0` s and `6.0` s (causing `TemporalEventEngine` to emit a new `object_appeared` reusing that `track_id`).
3. **Default `TrackerConfig` retained:** No parameter change is justified at D.1; `warehouse-loco` achieved `0` ID switches on all reference objects and `class_smoothing=True` eliminated all `7` observed class flips (`6` in `val`, `1` in `dev`) while preserving sustained class switches in regression tests.

---

## 3. Approved Warehouse Replays & Class-Smoothing Ablation

Evaluated at `5` Hz against `benchmarks/warehouse_reference.json@4f2c445` (`9` sparsely annotated frames, `22` reference instances across `622` sampled frames; `imageai-traffic-demo` excluded as quarantined).

> **Why IDF1 / HOTA is omitted:** `warehouse_reference.json` provides sparse keyframes (`4` of `300` frames in `real-camera-026-0000`, `1` of `262` in `Camera1-full`, `4` of `60` in `aisle-close-crop`). Dense frame-by-frame trajectory ground truth is not available to support IDF1 (`IDTP`/`IDFP`/`IDFN`) or HOTA denominators; exact counts and per-object tracklet sequences are reported instead.

### 3.1 Default Baseline Detector (`mobilenet-ssd`, `MIT`, 20 VOC classes — No Warehouse Classes)

| Recording (`Split`, Res, Thresh) | Smoothing | Sampled | `p95` (ms) | Spatial Matches | `class_ok` | Untracked Dets | Class Flips | ID Switches | Reference Object Examples |
|---|---|---|---|---|---|---|---|---|---|
| `real-camera-026-0000` (`val`, `1920x1080`, `0.25`) | `False` | `300` | `613.06` | `1/12` | `0/12` | `49` | `1` (`track 9`: `car:3, bicycle:1`) | `0` | `real_pallet_1`: `1/4` (`tids=['8']`, `chair`) |
| `Camera1-full` (`dev`, `1920x1080`, `0.18`) | `False` | `262` | `631.84` | `0/2` | `0/2` | `25` | `0` | `0` | `sim_forklift_1`: `0/1`, `sim_pallet_1`: `0/1` |
| `aisle-close-crop` (`dev_crop`, `300x830`, `0.18`) | `False` | `60` | `621.96` | `4/8` | `0/8` | `4` | `11` (`track 0`: `6`, `track 1`: `5`) | `1` | `sim_forklift_1`: `3/4` (`tids=['0','1','1']`, `bus:1, car:2`); `sim_pallet_1`: `1/4` (`tids=[]`, `chair`) |

### 3.2 Benchmark-Only Warehouse Detector (`warehouse-loco`, `AGPL-3.0`) — Raw vs. Smoothed Ablation

Detector (`loco-3760e6c7dac8`), sampling (`300`, `262`, `60` frames), and ByteTrack parameters held identical; only `TrackerConfig.class_smoothing` varied.

| Recording (`Split`, Res, Thresh) | Smoothing | Sampled | `p95` (ms) | Spatial Matches | `class_ok` | Untracked Dets | Class Flips | ID Switches | Reference Object Examples |
|---|---|---|---|---|---|---|---|---|---|
| `real-camera-026-0000` (`val`, `1920x1080`, `0.25`) | `False` | `300` | `329.97` | `7/12` | `7/12` | `59` | `6` (`track 5`: `forklift:21, pallet_truck:4, pallet:2`) | `0` | `real_forklift_1`: `4/4` (`['5','5','5','5']`); `real_pallet_1`: `3/4` (`['0','0','0']`); `real_pallet_2`: `0/4` |
| `real-camera-026-0000` (`val`, `1920x1080`, `0.25`) | `True` | `300` | `345.52` | `7/12` | `7/12` | `59` | **`0`** | `0` | `real_forklift_1`: `4/4` (`['5','5','5','5']`); `real_pallet_1`: `3/4` (`['0','0','0']`); `real_pallet_2`: `0/4` |
| `Camera1-full` (`dev`, `1920x1080`, `0.18`) | `False` | `262` | `340.93` | `0/2` | `0/2` | `862` | `1` (`track 4`: `stillage:11, forklift:1`) | `0` | `sim_forklift_1`: `0/1`, `sim_pallet_1`: `0/1` |
| `Camera1-full` (`dev`, `1920x1080`, `0.18`) | `True` | `262` | `363.49` | `0/2` | `0/2` | `862` | **`0`** | `0` | `sim_forklift_1`: `0/1`, `sim_pallet_1`: `0/1` |
| `aisle-close-crop` (`dev_crop`, `300x830`, `0.18`) | `False` | `60` | `367.60` | `3/8` | `3/8` | `17` | `0` | `0` | `sim_pallet_1`: `3/4` (`['2','2','2']`); `sim_forklift_1`: `0/4` |
| `aisle-close-crop` (`dev_crop`, `300x830`, `0.18`) | `True` | `60` | `351.91` | `3/8` | `3/8` | `17` | `0` | `0` | `sim_pallet_1`: `3/4` (`['2','2','2']`); `sim_forklift_1`: `0/4` |

---

## 4. What `D.2` and `D.3` Can Rely On

1. **Session-scoped integer string `track_id`s (`"0"`, `"1"`, ...):** Validated across brief occlusion (`400` ms), prolonged occlusion (`>= 2.0` s loss / `> 30` steps reacquisition), crossing/overlapping trajectories, and stationary objects. Initial detection frame of a tracklet has `track_id=None` and is excluded from temporal events.
2. **Epoch isolation & monotonic timestamps:** `SessionManager.submit_packet` rejects duplicate/out-of-order `source_pts_us` and triggers `reset_session()` on `epoch_id` change, resetting ByteTrack and `SessionTracker` state cleanly.
3. **Safe interruption semantics:** Missing coverage (`dt > 1,500,000` µs) and `close_session()` emit `coverage_interrupted` (`gap_flag=True`) without emitting false `object_exited_zone` or `object_visibility_lost` events.
4. **Regressions & Commands:**
   - `.\.venv\Scripts\python.exe -m pytest vision/tests/ -q` -> `41 passed, 1 skipped` (includes `7` new deterministic regression tests in `vision/tests/test_tracking_regression.py`).
   - `D:\Organized\Projects\FrameFlux\frameflux-b4\.venv\Scripts\python.exe -m pytest backend/tests/test_worker_tracking.py -v` -> `1 passed`.
   - `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py` -> passed (`0` cycles).
   - `.\.venv\Scripts\ruff.exe check vision/ backend/tests/test_worker_tracking.py benchmarks/warehouse_eval.py` -> passed.
   - `git diff --check` -> passed.
