# FrameFlux — Phase 8 Warehouse Engineering & Evaluation Report

**Date:** 2026-12-16  
**Hardware:** Windows host, 12th Gen Intel Core i7-1265U (10 cores / 12 threads), 31.44 GB RAM, CPU-only (no NVIDIA GPU)  
**Runtime:** Python `3.12.16`, `onnxruntime==1.32.0`, `opencv-python==4.12.0.88`, `supervision==0.33.3`, `trackers==2.7.1`, FastAPI `0.168.1`, Next.js `16.5.1`

## 1. Problem & Baseline Limitations

FrameFlux's warehouse pilot (`SKU47` scan-to-clip search) requires continuous track identity and accurate object-class propagation across zone boundaries. Evaluating the baseline `warehouse-loco` ONNX detector (`loco-3760e6c7dac8`) + `ByteTrackTracker` revealed three distinct failure modes:

1. **Class-label instability on continuous tracks:** On real SmartSpaces `Warehouse_026/Camera_0000.mp4`, the moving forklift (`tid=5`) flipped class labels **6 times** (`forklift`: 21, `pallet_truck`: 4, `pallet`: 2) across 300 sampled frames. On full-frame TalTech `Camera1.mp4`, rack `stillage` (`tid=4`) flipped once to `forklift`.
2. **Stale class propagation in `TemporalEventEngine`:** `TemporalEventEngine` previously copied `det.label` only on initial track creation, causing corrected tracks (`forklift → pallet`) to emit `forklift` appearances and fail `pallet`-only zone filters.
3. **Detector scale limit on full-frame 1080p:** In full-frame `Camera1.mp4` (1920×1080 letterboxed to 640×640), the moving pallet spans only ~35×33 px (`0/1` detected at `42.42 s`), whereas the `300×830` `aisle-close.mp4` development crop recovers `3/4` reference frames and 22 consecutive track samples (`tid=2`).

## 2. Interventions & Quantitative Results

### 2.1 Track Class Smoothing & Event Propagation
- **Intervention:** Confidence-weighted sliding-window class hysteresis (`window=15`, `switch_margin=1.5`) in `SessionTracker` (enabled for `warehouse-loco`), synchronized class updates in `TemporalEventEngine` with incompatible-zone invalidation (no fake exits/entries), and class-continuity guard in `backend/app/api/warehouse.py:find_movement`.
- **Reproducible Evaluation (`python -m benchmarks.warehouse_eval`, bipartite IoU >= 0.25, adjacent transition counting):**

| Recording | Mode | Spatial Matches | Class-OK Matches | Adjacent Class Flips | ID Switches (Refs) | p95 Inference (ms) |
|---|---|---|---|---|---|---|
| `real-camera-026-0000.mp4` (300 frames @ 0.25) | `--no-class-smoothing` | `7/12` | `7/12` | `6` | `0` | `67.46` |
| `real-camera-026-0000.mp4` (300 frames @ 0.25) | `class_smoothing=True` | `7/12` | `7/12` | **`0`** | `0` | `67.10` |
| `Camera1.mp4` full-frame (262 frames @ 0.18) | `--no-class-smoothing` | `0/2` | `0/2` | `1` | `0` | `74.87` |
| `Camera1.mp4` full-frame (262 frames @ 0.18) | `class_smoothing=True` | `0/2` | `0/2` | **`0`** | `0` | `91.83` |
| `aisle-close.mp4` dev crop (60 frames @ 0.18) | `--no-class-smoothing` | `3/8` | `3/8` | `0` | `0` | `65.31` |
| `aisle-close.mp4` dev crop (60 frames @ 0.18) | `class_smoothing=True` | `3/8` | `3/8` | `0` | `0` | `85.50` |

### 2.2 PRD §35 720p Workload & Bounded Queue (`python -m benchmarks.prd_gates`)
- **`mobilenet-ssd` (1280×720, 75 frames after 10 warmup):** p50 `43.03 ms`, p95 `49.37 ms` (≤ 180 ms), max offline `21.34 FPS` (≥ 4.75 FPS).
- **`warehouse-loco` (1280×720, 75 frames after 10 warmup):** p50 `52.53 ms`, p95 `68.68 ms` (≤ 180 ms), max offline `17.00 FPS` (≥ 4.75 FPS).
- **Bounded 1-slot queue:** 15 rapid frames → 5 completed, 10 dropped, queue depth ≤ 1.

### 2.3 PRD Phase 5 50-Query Retrieval Evaluation (`python -m benchmarks.retrieval_eval`)
- **Dataset:** 50 judged queries (40 positive class+zone queries, 10 negative out-of-vocabulary queries).
- **Results:** `Recall@1 = 0.80`, `Recall@5 = 1.00` (≥ 0.80 target), `Recall@10 = 1.00`, `MRR = 0.90`, `abstention_accuracy = 1.00`, `citation_validity = 0.88`.

### 2.4 PRD Phase 6 Adaptive Sampling (Negative Result)
- `benchmarks/run_benchmarks.py` on continuous highway traffic (`public/demo.mp4`, 300 frames): `motion-adaptive` 10 Hz analyzed `100/100` frames (`13,254.9 ms`) vs `fixed` 10 Hz (`14,276.5 ms`), failing the ≥ 20% compute reduction gate on continuous-motion footage. Fixed 5 Hz remains the default.

## 3. Known Limits & Deferred Gates
- **Sparse Reference Set:** `benchmarks/warehouse_reference.json` covers 9 sampled frames across 3 recordings; formal `mAP`, `IDF1 >= 0.75`, and `HOTA` require an exhaustively annotated multi-scene corpus.
- **Physical Hardware & Long Soak:** Physical camera glass-to-overlay marker latency, 1-hour LiveKit soak, and `pgvector` HNSW on live PostgreSQL 17 remain unverified on this Windows host without Docker/PostgreSQL/GPU.
- **Scale & Occlusion:** Full-frame 1080p misses small distant pallets (~35×33 px), and `real_pallet_1` splits (`tid 0 → tid 6`) during >5 s forklift occlusion.
