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

