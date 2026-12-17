# Milestone E.1 — Local Image–Text Dual Encoder (`ML.7` + `ML.8` + `E.1`)

Status: **PASSED (Provisional CPU baseline; held-out `K.1` gate carried forward)**
Tested baseline SHA: `2b453ca64b1c1bf004f244ad31cc096401257320` (`work/warehouse-e1` branched from `dev`)
Evaluation Date: `2026-12-18`

---

## 1. Pinned Environment & Resource Preflight

Per `docs/warehouse/compatibility.md`, `torch==2.15.0+cpu` previously failed on this Windows host (`WinError 126` on `shm.dll`). All Torch/OpenCLIP/Transformers execution ran in an isolated Linux CPU Docker container (`ml/environments/encoder/Dockerfile`), keeping the core FastAPI `.venv` untouched.

- **Host hardware:** Windows 11, 12th Gen Intel Core i7-1265U (10C/12T), 31.44 GB host RAM (`C:` 134.94 GB free, `D:` 154.81 GB free).
- **Isolated Linux CPU runtime (`frameflux-e1-encoder:py312-cpu`):**
  - Base image: `python:3.12-slim` (`Python 3.12.16`), Docker `29.10.1`, `CPUs=12`, `MemTotal=16,473,923,584` bytes (~15.34 GiB).
  - Pinned packages (`ml/environments/encoder/requirements.txt` + `Dockerfile`, `pip check` exit `0`):
    - `torch==2.6.0+cpu`, `torchvision==0.21.0+cpu`
    - `open-clip-torch==2.32.0`, `transformers==4.51.3`, `huggingface_hub==0.30.2`, `safetensors==0.5.3`
    - `sentencepiece==0.2.0`, `protobuf==5.29.4`, `pillow==11.2.1`, `numpy==2.2.6`, `av==19.1.0`
    - `psutil==7.0.0`, `pytest==8.3.5`, `mlflow==2.22.0`, `opencv-python-headless==4.11.0.86`, `greenlet==3.5.6`, `aiosqlite==0.22.1`, `pydantic-settings==2.16.4`

---

## 2. Frozen Inputs, Fixture Hashes, and Relevance Manifest

### Verified Video Fixtures (`.models/warehouse/`, gitignored)

| Fixture ID | File | Split | Group | SHA-256 |
|---|---|---|---|---|
| `taltech-camera1` | `Camera1.mp4` | `dev` | `grp_taltech_cam1` | `f4ca29337818aa33d19574152d162b226b2c008d27ea4885365e10b9c32c3a63` |
| `taltech-aisle-close-crop` | `aisle-close.mp4` | `dev` | `grp_taltech_cam1` | `373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430` |
| `smartspaces-warehouse-026-cam0` | `real-camera-026-0000.mp4` | `val` | `grp_smartspaces_026_cam0` | `83ed232a2f5fe3031807ed19020e1a44fe386e89b68f9bea621797f1552c9cda` |
| `synthetic-timestamp-marker` | `timestamp_marker.mp4` | `synthetic_mechanics` | `grp_synthetic_marker` | `a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c` |

### E.1 Relevance Pair Manifest (`tests/fixtures/warehouse/e1_relevance_pairs.json`)

- **SHA-256:** `dc2090bc4d722e5bcbf7ac7c7d8f9e0a8b0551455627fc2c9462342a818e03ea`
- **Constructed before model evaluation:** Yes (`10` candidate images: `6` `full_frame`, `4` `crop`; `10` text queries: `9` positive queries + `1` absent-concept negative query `e1_q10_absent_crane_negative`).
- **Missing independent relevance evidence:** Per `ml/datasets/manifests/splits.json` (`v1.0.0`), `test` has **`0` fixtures** (`held_out_test_shortfall: true`). All E.1 pairs come from approved `dev` (`grp_taltech_cam1`) and `val` (`grp_smartspaces_026_cam0`) footage for exploratory comparison only. `synthetic-timestamp-marker` is excluded from semantic quality scoring, and `public/demo.mp4` remains quarantined.

---

## 3. Candidate Models & Contract (`backend/app/memory/semantic_encoder.py`)

`backend/app/memory/embeddings.py` (`ff-spatial-hsv-v1`, 64-dim) is preserved untouched. `backend/app/memory/semantic_encoder.py` provides `encode_images(images) -> float32[N, D]`, `encode_texts(texts) -> float32[N, D]`, `model_metadata()`, `validate_and_normalize_vectors()`, `assert_compatible_metadata()`, and `cosine_similarity_matrix()`.

| Field | Candidate 1 (`openclip`) | Candidate 2 (`siglip`) |
|---|---|---|
| `model_key` | `openclip-vit-b-32-laion2b_s34b_b79k` | `siglip-base-patch16-224` |
| `architecture` | `ViT-B-32` | `SigLIP-B/16` |
| `pretrained_id` | `laion2b_s34b_b79k` | `google/siglip-base-patch16-224` |
| `checkpoint_digest` (SHA-256) | `ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6` | `2c63cb7d1f2e95ba501893cbb8faeb4ea9a3af295498d35097126228659c2af8` |
| `dimension` | `512` | `768` |
| `preprocess_revision` | `open_clip==2.32.0:ViT-B-32:laion2b_s34b_b79k:val` | `transformers==4.51.3:google/siglip-base-patch16-224:processor` |
| `tokenizer_revision` | `open_clip==2.32.0:ViT-B-32:bpe` | `transformers==4.51.3:google/siglip-base-patch16-224:spiece` |
| `normalization` / `precision` | `l2` / `float32` | `l2` / `float32` |
| `input_resolution` | `[224, 224]` | `[224, 224]` |
| `license_ref` | `MIT (laion/CLIP-ViT-B-32-laion2B-s34B-b79K)` | `Apache-2.0 (google/siglip-base-patch16-224)` |

---

## 4. Benchmark Comparison (CPU, `float32`, `warmup=2`, `repetitions=5`)

Machine-readable source: `reports/E.1/benchmark_results.json`.

### 4.1 Throughput, Latency, Memory, and Storage

| Metric | `openclip` (`ViT-B-32`) | `siglip` (`SigLIP-B/16`) |
|---|---:|---:|
| Model load time (s) | `97.535` | `116.588` |
| Image batch=1 mean / p50 (ms) | `171.19` / `166.75` (`5.84 imgs/s`) | `464.62` / `446.05` (`2.15 imgs/s`) |
| Image batch=4 mean / p50 (ms) | `569.45` / `554.51` (`7.02 imgs/s`) | `1560.64` / `1590.11` (`2.56 imgs/s`) |
| Image batch=8 mean / p50 (ms) | `909.61` / `997.76` (`8.79 imgs/s`) | `3107.68` / `3149.23` (`2.57 imgs/s`) |
| Text single mean / p50 (ms) | `223.80` / `181.52` | `190.23` / `180.38` |
| Text batch=10 mean (ms) | `891.25` | `1419.09` |
| Process RSS after inference (MB) | `1171.27` | `1914.07` |
| Raw storage per vector (bytes) | `2048` (`512 × 4`) | `3072` (`768 × 4`) |

### 4.2 Retrieval Quality (`10` queries: `9` positive, `1` negative)

| Metric | Legacy `ff-spatial-hsv-v1` + `ILIKE` | `openclip` (`ViT-B-32`) | `siglip` (`SigLIP-B/16`) |
|---|---|---|---|
| Modalities supported | Image-only HSV + event metadata `ILIKE` | Image + Text shared space | Image + Text shared space |
| Positive Recall@1 | `0/9` (`0.0000`, no text encoder) | `3/9` (`0.3333`) | `3/9` (`0.3333`) |
| Positive Recall@5 | N/A | `6/9` (`0.6667`) | `6/9` (`0.6667`) |
| Positive Recall@10 | N/A | `9/9` (`1.0000`) | `9/9` (`1.0000`) |
| MRR (positive queries) | N/A | `0.5149` | `0.5176` |
| Full-frame R@1 (`view_scope=full_frame`) | N/A | `3/5` | `2/5` |
| Crop R@1 (`view_scope=crop`) | N/A | `0/4` | `1/4` |
| Hard-negative top-1 errors | N/A | `2/9` | `4/9` |
| Hard-negative above first positive | N/A | `4/9` | `6/9` |
| Positive top-1 sim (mean / min) | N/A | `0.33772` / `0.28469` | `0.12572` / `0.07539` |
| Negative query (`e1_q10`) top-1 sim | N/A | `0.15114` | `-0.05693` |

### 4.3 Observed Failure Modes

1. **Full-frame scene bias over isolated crops (`e1_q04`, `e1_q05`):** When queries mention `"in a warehouse"` or `"on the warehouse floor"`, both models rank full-frame warehouse scenes above the tight single-object crops (`crop_real_pallet_1218` at rank 7 for OpenCLIP; `crop_real_forklift_1218` at rank 8). This confirms E.2/F.2 should index **both** full-frame scene observations and object crops with separate provenance/filters rather than competing uncalibrated in a single flat pool.
2. **Hard-negative confusion on `carrying` vs `nearby` (`e1_q07`):** Dual encoders capture coarse visual semantics (`forklift`, `blue`, `3D rendered`) well, but fine spatial/action relations (`"forklift carrying a pallet"` vs `ff_real_026_1338` passing near stationary `real_pallet_1`) remain challenging without temporal context or VLM verification (G.2).

---

## 5. Offline Cache Verification (`--network none`)

After downloading both checkpoints into `.models/warehouse/e1/hf_cache` (`1355.19 MB` total), outbound networking was disabled via Docker `--network none` with `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`:
- `benchmarks/e1_encoder_benchmark.py --offline`: exited `0`, reproducing exact `openclip` (`recall_at_1=0.3333`, `mrr=0.5149`) and `siglip` (`recall_at_1=0.3333`, `mrr=0.5176`) results from local cache.
- `pytest backend/tests/test_semantic_encoder.py -v` with `FRAMEFLUX_E1_RUN_MODEL_SMOKE=1`: **`11 passed in 82.56s`** (`9` contract tests + `2` real-model offline smokes).

---

## 6. Decisions (`E.1` Provisional Choice & `ML.8` Conditional Training)

- **Provisional Encoder Choice (`E.1` / `ML.7`):** Select **`openclip-vit-b-32-laion2b_s34b_b79k`** (`ViT-B-32`, `512`-dim `float32`, L2-normalized, MIT license) for E.2/E.3 development. On the identical `dev`/`val` fixture, it matched SigLIP's Recall@1/5/10 (`3/9`, `6/9`, `9/9`) with half the hard-negative top-1 errors (`2/9` vs `4/9`), **2.7× faster batch-1 image latency** (`171.19 ms` vs `464.62 ms`), **3.4× faster batch-8 throughput** (`8.79` vs `2.57 imgs/s`), **39% lower RSS** (`1171 MB` vs `1914 MB`), and **33% smaller vector storage** (`2048 B` vs `3072 B`). The held-out `K.1` test gate remains open until independent real warehouse cameras are provisioned.
- **`ML.8` Conditional Contrastive Tuning Decision:** **`skipped_conditional`**. Although hard-negative failures were observed (`e1_q07`, crop-vs-scene bias), the current corpus lacks an approved 5k–10k reviewed pair dataset (only 9 sparse reference frames across 2 camera angles exist) and has `0` held-out test recordings. **Revisit condition:** Re-evaluate `ML.8` once `ML.1.2`/`B.1`/`ML.3` provision independent multi-camera warehouse recordings with reviewed image–text pairs and an agreed validation protocol.
- **MLflow Disclosure:** Local file-backed MLflow (`file:///workspace/.models/warehouse/e1/mlruns`, experiment `frameflux/embeddings`) logged both runs (`openclip` run ID `995c8593d55b4797912ec13f5168b125`); the full Compose `mlops` PostgreSQL+proxy server was not used for this local spike.

---

## 7. E.2 / E.3 Handoff Contract

- **Model namespace & version:** `model_key = "openclip-vit-b-32-laion2b_s34b_b79k"`, `checkpoint_digest = "ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6"`, `preprocess_revision = "open_clip==2.32.0:ViT-B-32:laion2b_s34b_b79k:val"`, `tokenizer_revision = "open_clip==2.32.0:ViT-B-32:bpe"`. Keep `ff-spatial-hsv-v1` (`64`-dim) strictly isolated.
- **Vector schema for E.3 (`pgvector`):** Dimension `512` (read dynamically from `model_metadata().dimension`, not assumed), `float32`, `l2` normalized, `2048` raw bytes/vector (`vector(512)` in `visual_vectors_v1`).
- **Input validation:** `encode_images` accepts non-empty sequences of RGB `PIL.Image.Image` or `(H, W, 3)` `uint8` RGB `np.ndarray`; rejects empty lists, non-RGB modes, and non-finite/zero-norm outputs. `encode_texts` accepts non-empty sequences of non-blank strings.
- **Measured CPU budget for E.2:** `~7.02 imgs/s` at batch size `4` (`569 ms/batch`), `~8.79 imgs/s` at batch size `8` (`910 ms/batch`), `~1.17 GB` RSS, `224×224` input resolution.

---

## 8. Commands & Verification Log

```powershell
# 1. Build isolated Linux CPU runtime
docker build -t frameflux-e1-encoder:py312-cpu ml/environments/encoder

# 2. Run online benchmark (downloads weights to gitignored .models/warehouse/e1/hf_cache)
docker run --rm -e PYTHONPATH=/workspace -e GIT_SHA=$sha -e HF_HOME=/workspace/.models/warehouse/e1/hf_cache -v "${PWD}:/workspace" frameflux-e1-encoder:py312-cpu python benchmarks/e1_encoder_benchmark.py --cache-dir /workspace/.models/warehouse/e1/hf_cache --out /workspace/reports/E.1/benchmark_results.json --git-sha $sha

# 3. Verify offline inference (--network none)
docker run --rm --network none -e PYTHONPATH=/workspace -e GIT_SHA=$sha -e HF_HOME=/workspace/.models/warehouse/e1/hf_cache -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 -v "${PWD}:/workspace" frameflux-e1-encoder:py312-cpu python benchmarks/e1_encoder_benchmark.py --offline --cache-dir /workspace/.models/warehouse/e1/hf_cache --out /workspace/reports/E.1/offline_smoke.json --git-sha $sha
docker run --rm --network none -e PYTHONPATH=/workspace -e FRAMEFLUX_E1_RUN_MODEL_SMOKE=1 -e HF_HOME=/workspace/.models/warehouse/e1/hf_cache -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 -v "${PWD}:/workspace" frameflux-e1-encoder:py312-cpu pytest backend/tests/test_semantic_encoder.py -v

# 4. Host core lint & unit tests
ruff check backend/app/memory/semantic_encoder.py backend/tests/test_semantic_encoder.py benchmarks/e1_encoder_benchmark.py
pytest backend/tests/test_semantic_encoder.py backend/tests/test_memory_and_search.py vision/tests/test_a3_registry.py -q
```
