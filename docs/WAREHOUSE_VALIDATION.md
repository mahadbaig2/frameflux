# Warehouse pilot validation

## Dataset and model

| Asset | Provenance and purpose |
|---|---|
| TalTech Camera1 | [Lahk and Ernits, v1, MIT](https://doi.org/10.48726/e9wxe-qpv69). A simulated warehouse recording, 1920 × 1080 at 24 FPS. The replay uses seconds 36–48 cropped to the aisle. |
| SmartSpaces Warehouse_026 Camera_0000 | [NVIDIA PhysicalAI-SmartSpaces, CC BY 4.0](https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces). A real 60-second warehouse camera recording used for spot checks. |
| Warehouse LOCO detector | [AllanDai FreightLens YOLO11n](https://huggingface.co/AllanDai/freightlens-yolo11n-loco), AGPL-3.0 weights with a pinned ONNX export. The model card reports weak forklift results. Model and media artifacts are downloaded separately and excluded from Git. |

## Reproduce

Install the optional CPU detector runtime and the evaluation dependencies.

```sh
python -m pip install -r requirements-dev.txt -r requirements-warehouse.txt
python -m benchmarks.warehouse_assets --model --real --crop
python -m benchmarks.warehouse_tracks --video .models/warehouse/real-camera-026-0000.mp4 --result .models/warehouse/real-tracks.json
python -m benchmarks.warehouse_tracks --video .models/warehouse/aisle-close.mp4 --result .models/warehouse/aisle-close.json --threshold 0.18
python -m benchmarks.warehouse_eval --out .models/warehouse/eval_report.json
```

Use a separate evaluation database and upload directory. This example uses PowerShell from the repository root.

```powershell
$env:FRAMEFLUX_DATABASE_URL = 'sqlite+aiosqlite:///./.models/warehouse/replay.db'
$env:FRAMEFLUX_UPLOADS_DIR = '.models/warehouse/uploads'
python -m alembic upgrade head
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8125 --ws wsproto
```

From a separate terminal run `python -m benchmarks.warehouse_workflow`.
The script uploads the crop, samples the server file decoder at 5 Hz source-time,
waits for actual detector predictions, and uses the emitted origin entry to
associate the mock SKU47 scan. It checks the matching clip, byte-range access,
duplicate import and missing evidence for SKU48. Results and CSV content are
saved to `.models/warehouse/workflow.json`. The test selects an observed entry
during the known pickup interval. In the pilot UI the operator confirms that
same association with the observed track.

## Findings

- On the real SmartSpaces camera, the 5 Hz replay sampled 300 frames at 0.25
  confidence. Visual checks confirmed a stationary pallet and the same moving
  truck under a stable track ID at the checked points around 40.6–46.6 s.
  The truck alternated between forklift and pallet truck labels. The forklift
  label appeared 21 times on that ID. Moving-pallet identity was not verified
  on the real clip. Inference p95 was 144 ms on this run.
- A full-frame pass of the simulated TalTech recording produced no forklift
  detections at that threshold and did not retain a usable moving pallet
  track. The aisle crop at 0.18 retained the moving pallet over 22 consecutive
  samples, from 5.00 to 9.21 s in the cropped recording. Six sampled frames
  were checked visually along the trajectory.
- The isolated API replay processed 55 samples and returned the scan-linked
  departure at 6.42 s and arrival at 8.21 s. The evidence segment spans
  4.42–11.21 s in the crop. The identity link was a mock scan attached to an
  actual detected track. No events were inserted directly into the database.
- NVIDIA's warehouse RT-DETR export was evaluated for compatibility. It
  requires a TensorRT custom operator unavailable in the local CPU runtime.

These are two views and a scoped workflow replay. They do not establish
warehouse-wide accuracy, IDF1 or live throughput.

## Tracking evaluation and class-flip fix

An independently labeled compact reference set ([warehouse_reference.json](../benchmarks/warehouse_reference.json), grounded in decoded grid frames from `real-camera-026-0000.mp4`, full-frame `Camera1.mp4`, and the `aisle-close.mp4` development crop at 5 Hz) was evaluated before and after adding confidence-weighted track class smoothing (`SessionTracker`, enabled for `warehouse-loco` with `class_smoothing_window=15`, `class_switch_margin=1.5`).

| Recording | Metric | Before (`--no-class-smoothing`) | After (`class_smoothing=True`) |
|---|---|---|---|
| `real-camera-026-0000.mp4` (300 frames @ 0.25) | Adjacent class flips | `6` (`tid 5`) | `0` |
| `real-camera-026-0000.mp4` | Spatial / class-ok / `real_forklift_1` / `real_pallet_1` / `real_pallet_2` | `7/12` / `7/12` / `4/4` / `3/4` / `0/4` | `7/12` / `7/12` / `4/4` / `3/4` / `0/4` |
| `Camera1.mp4` full-frame (262 frames @ 0.18) | Adjacent class flips | `1` (`tid 4`) | `0` |
| `Camera1.mp4` full-frame (frame 1018, 42.42 s) | `sim_forklift_1` / `sim_pallet_1` | `0/1` / `0/1` | `0/1` / `0/1` (scale limit: ~35×33 px at 640×640) |
| `aisle-close.mp4` dev crop (60 frames @ 0.18) | Spatial / `sim_pallet_1` / `sim_forklift_1` / flips | `3/8` / `3/4` (`tid 2`) / `0/4` / `0` | `3/8` / `3/4` (`tid 2`) / `0/4` / `0` |

### Verified isolated SKU47 API and browser replay

- Replayed against an isolated SQLite database (`.models/warehouse/replay_verify.db`) and upload directory (`.models/warehouse/uploads_verify`) on port `8126` (`55` samples, `track_id="2"`, `departed_s=6.42`, `arrived_s=8.21`, clip `4.42–11.21 s`).
- Duplicate CSV import returned `repeated=1` (idempotent).
- Browser verification in headless Chrome on `/warehouse` confirmed `PALLET-47 · Pickup aisle → Exit aisle`, cited observation IDs, `<video>` seek to `4.417 s`, playback stopping at `11.314 s`, and `SKU48` returning `No recorded move matches this SKU and zone pair.`

### Remaining limitations

- The compact reference set (9 labeled frames across 3 recordings) is a targeted failure benchmark, not a formal PRD IDF1 or event precision/recall corpus.
- Full-frame 1920×1080 `Camera1.mp4` still misses the distant moving pallet (~35×33 px after 640×640 letterboxing) and the synthetic blue forklift.
- `real_pallet_1` in `real-camera-026-0000.mp4` still loses track during >5 s forklift occlusion (`tid 0` → `tid 6` at `49.8 s`).

