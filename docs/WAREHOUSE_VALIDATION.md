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
