# FrameFlux Benchmarks

## Hardware & Environment Profile (Recorded 2026-12-15)

- **OS:** Windows
- **CPU:** 12th Gen Intel(R) Core(TM) i7-1265U (10 cores, 12 logical processors)
- **RAM:** 31.44 GB
- **GPU:** None (CPU-only)
- **Python:** 3.12.16 (`opencv-python==4.12.0.88`, `supervision==0.33.3`, `trackers==2.7.1`, `numpy==2.2.6`)

## Reference Fixture

- **File:** `public/demo.mp4`
- **SHA-256:** `185f562ed82a874f72cb361dde93254b64027a0656b304f0cad7c9b4c7fcbae6`
- **Resolution / FPS / Frames:** 640×360, 25.0 FPS, 2,115 frames (84.6 s)

## Baseline Measurement: MobileNet SSD + ByteTrack (`vision.py:detect`)

Executed on 2026-12-15 across all 2,115 frames of `public/demo.mp4` (`threshold=0.55`, `cv2.setNumThreads(2)`):

| Metric | Measured Value | PRD §35 Provisional Target |
|---|---|---|
| Mean processing time | 65.72 ms | — |
| p50 processing time | 64.94 ms | — |
| p95 processing time | 70.75 ms | ≤ 180 ms (warm model) |
| Max processing time | 129.68 ms | — |
| Max offline CPU throughput | 15.2 FPS | 5–15 effective FPS |
| Mean detections/frame | 3.81 | — |

Note: This measures pure server-side `detect()` (OpenCV DNN forward + ByteTrack update) without HTTP/JPEG transport overhead.

## Phase 6: Fixed-Rate vs Motion-Adaptive Sampling (`benchmarks/run_benchmarks.py`)

Executed on 2026-12-15 across the first 300 frames of `public/demo.mp4` (`mobilenet-ssd`, `cpu`, `threshold=0.50`):

| Policy | Target FPS | Analyzed Frames | Events | Total Compute (ms) | Mean (ms) | p95 (ms) |
|---|---|---|---|---|---|---|
| `fixed` | 5.0 Hz | 60 | 33 | 8,152.8 | 135.88 | 170.33 |
| `fixed` | 10.0 Hz | 100 | 44 | 14,276.5 | 142.77 | 231.35 |
| `motion-adaptive` | 10.0 Hz | 100 | 44 | 13,254.9 | 132.55 | 141.02 |

**Finding:** On `public/demo.mp4` (continuous highway traffic), motion-adaptive sampling did not skip frames because scene motion exceeded the threshold on every sample interval. Thus it did not achieve the PRD §37 ≥20% compute savings target on continuous-motion footage; fixed-rate 5 Hz remains the default baseline.


## Milestone 1 CPU detector comparison, 2026-12-15

Windows i7-1265U, same demo hash as above, RGB frames 0-89, batch one, score
threshold 0.5, 30 warmups then 60 measured frames. Single exploratory run,
cached weights, no decode, tracking, transport or rendering in the timings.
MobileNet uses two OpenCV threads. Nano uses three CPU threads in PyTorch
or ORT. ONNX includes normalization and score filtering but no final box
conversion. System load was uncontrolled. Do not use this as a soak or accuracy gate.

| Detector | Load s | First ms | p50 ms | p95 ms | Offline FPS |
|---|---:|---:|---:|---:|---:|
| MobileNet SSD | 0.20 | 439 | 55 | 222 | 12.00 |
| RF-DETR Nano native | 20.58 | 1081 | 1022 | 1079 | 1.16 |
| RF-DETR Nano ONNX CPU | 0.48 | 293 | 285 | 375 | 3.32 |

Keep MobileNet as the local default. None passed the 180 ms p95 target
in this run. Both Nano paths counted 1173 detections with counts agreeing
on all 60 frames. This does not establish localization, class or tracking quality.
No labeled ground truth, GPU or isolated inference server comparison in this run.
The export is fixed at 384x384. Nano checkpoint SHA256
d8d6b9ee57d4d0ed2b1f305163624712a0532cb7bce0c747317984fc5457440d.

Use Python 3.12 with the project dependencies plus torch 2.15.0+cpu,
torchvision 0.29.2+cpu, rfdetr 1.13.2, onnx 1.23.2, onnxscript 0.7.2 and
onnxruntime 1.32.0. Provision models online first. Raw timings go to .models/.

```sh
python -m benchmarks.detectors --model mobilenet-ssd
python -m benchmarks.detectors --model rfdetr-nano --export
python -m benchmarks.detectors --model onnx
```

## Native media smoke results

Chrome simulated webcam, LiveKit 1.8.4 on Docker Desktop, isolated MobileNet
worker, 5 Hz selection. After six seconds of warmup, the browser received
150 predictions in 30 seconds (5.00/s) with zero JPEG frame POSTs. Inference
p50/p95 was 63.59/74.81 ms. Worker age p50/p95 was 78/94 ms from SDK receipt
to prediction. Neither includes source capture or overlay rendering. The
session counters including warmup showed 732 frames received, 549 skipped
by policy, 183 completed and zero replacements.

The control-plane test disconnected the metadata socket and blocked session
creation for five seconds. All ten trials delivered predictions in a new
session 2.87-2.92 seconds after access returned. This uses demo playback.
It does not emulate full network loss or a physical camera disconnect.
A separate test killed the child process and verified API liveness, interrupted
session status and replacement. RGB corner rotation and MP4 range reads
and decoding are covered in backend/tests/test_native_media.py.

## One-hour LiveKit stability run

The Windows host published 108,000 synthetic 720p frames at 30 Hz using the
demo traffic clip and sampled at 5 Hz. The API used an isolated SQLite
database. The run included concurrent development work, dependency installs
and tests, so it measures loaded-host behavior. This was the Milestone 1
runtime before the Milestone 2 diagnostics and persistence changes.

| Metric | Observed | PRD §35 gate |
|---|---:|---:|
| Duration | 3,600 s without a crash | 1 hour |
| Predictions | 16,452 (4.57/s) | ≥4.75/s |
| Inference p50 / p95 | 129.9 / 260.8 ms | p95 ≤180 ms |
| SDK receipt to result p50 / p95 | 156.0 / 406.5 ms | Separate from capture-to-overlay |
| API process-tree median RSS, minutes 10–15 / 55–60 | 420.3 / 203.9 MiB | Inspect final median against initial window |

RSS decreased after Windows trimmed resident pages. These measurements do not
establish retained heap size. No sustained RSS growth was observed. Throughput
and inference latency missed the stated gates. There were 1,493 pending-frame
replacements. Browser display FPS, optical latency and labeled accuracy were
outside this harness.

With local LiveKit running and `requirements-dev.txt` installed, run
`python -m benchmarks.soak` from the repository root. The harness uses
loopback port 8124 and writes samples and summary under `.models/`.
