# Milestone E.3 — PostgreSQL Vector Schema and Exact Retrieval (`E.3` + `OP.5`)

Status: **PASSED (Live PostgreSQL 17.12 + pgvector 1.0.0 verified; parent-table FKs deferred to B.3/D.4/E.2)**
Starting `origin/dev` SHA: `26d36d922a731a91c58458e6629031b8131058c1` (Merge PR #1 from `work/warehouse-integration-1`, including `9068aed46dd0f925000eeba214dda5af270af7c0`)
Work branch: `work/warehouse-e3`
Evaluation Date: `2026-12-18`

---

## 1. Isolated PostgreSQL & Environment Verification

- **PostgreSQL container:** `frameflux-e3-pgvector` (`pgvector/pgvector:pg17`) on `127.0.0.1:55433`, database `frameflux_e3`, user `frameflux_e3`.
  - `SELECT version();` → `PostgreSQL 17.12 (Debian 17.12-1.pgdg13+1) on x86_64-pc-linux-gnu, compiled by gcc (Debian 14.2.0-19) 14.2.0, 64-bit`
  - `CREATE EXTENSION IF NOT EXISTS vector; SELECT extname, extversion FROM pg_extension WHERE extname='vector';` → `vector | 1.0.0`
- **Python environment:** Isolated `D:\Organized\Projects\FrameFlux\frameflux-e3\.venv` (`Python 3.12.16`, `SQLAlchemy 2.1.10`, `alembic 1.20.1`, `psycopg 3.3.10`, `psycopg-binary 3.3.10`, pinned `pgvector==0.4.1` in `requirements.txt`, `pip check` exit `0`).
- **Windows async note:** Per `A.2.md`, `psycopg` async on Windows requires `asyncio.SelectorEventLoop`; tests and verification scripts use `asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)`.

---

## 2. Schema, Migration Coordination, and Encoder Namespace

- **Confirmed `E.1` acceptance:** `docs/warehouse/tracker.yaml` records `E.1` as `passed` (`743c3467309161085d61c21de79f937ec0921b35`) with provisional choice `openclip-vit-b-32-laion2b_s34b_b79k` (`512`-dim `float32`, `l2` normalized, checkpoint digest `ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6`).
- **Single-owner table coordination (B.3 / D.4 / E.2):**
  - `recordings` (owned by **B.3**), `visual_observations` (owned by **D.4/E.2**), and `visual_segments` (owned by **E.2**) do not exist yet on `dev`.
  - **E.3** adds only `embedding_models` and `visual_vectors_v1` via unique additive Alembic revision `e3f1a9c2b401` (`down_revision = "d182a20f91c4"`), enforcing FKs to existing `video_sources.id` (`ON DELETE CASCADE`) and `embedding_models.model_key` (`ON DELETE RESTRICT`).
  - `observation_id`, `segment_id`, and `recording_id` are stored as non-null indexed logical UUID references; cross-table FKs to `recordings`, `visual_segments`, and `visual_observations` are deferred until those parent tables land.
  - Legacy `event_evidence.embedding_json` (`ff-spatial-hsv-v1`) and SQLite development fallback (`Vector(512).with_variant(JSON(), "sqlite")`) are preserved; `search_exact_cosine()` explicitly rejects SQLite (`RuntimeError`).

---

## 3. Exact Cosine Retrieval, NumPy Parity, and Query Plan

- **Repository (`backend/app/memory/vector_store.py`):**
  - `register_embedding_model()`: enforces `dimension == 512`, `normalization == "l2"`, and immutable `checkpoint_digest` / `preprocess_revision` / `tokenizer_revision`.
  - `insert_visual_vector()`: validates non-null, finite, L2-normalized 512-dim vectors and exact metadata match before insert; rejects duplicate `(observation_id, model_key)` via composite PK.
  - `search_exact_cosine()`: filters by `model_key`, `checkpoint_digest`, `preprocess_revision`, `tokenizer_revision`, `source_id IN (:authorized_source_ids)` (fail-closed on empty list), `is_available = true`, and `capture_at >= start_utc AND capture_at < end_utc`, ordered by `embedding <=> :query_vector ASC, observation_id ASC`.
- **Real OpenCLIP sample verification (`tests/fixtures/warehouse/e3_openclip_sample.json`):**
  - Generated offline (`--network none`) using `frameflux-e1-encoder:py312-cpu` from cached `openclip-vit-b-32-laion2b_s34b_b79k` on `real-camera-026-0000.mp4` (frame `1218`) and `Camera1.mp4` (frame `1018`).
  - `search_exact_cosine` matched `numpy_exact_cosine_reference` rank-for-rank and within `< 1e-5` cosine distance, including deterministic tie-breaking (`obs_tie_a < obs_tie_b`).
- **Disposable populated corpus (`200` vectors, `reports/E.3/pgvector_evidence.json`):**
  - `EXPLAIN (ANALYZE, BUFFERS)`: `Seq Scan on visual_vectors_v1 v` (`rows=100`, `Rows Removed by Filter: 100`, `Buffers: shared hit=211`) → `Sort Method: top-N heapsort Memory: 26kB`, `Planning Time: 0.275 ms`, `Execution Time: 0.358 ms`.
  - End-to-end async Python query latency (10 runs): **`p50 = 6.481 ms`**, **`p95 = 7.509 ms`**. ANN/HNSW is intentionally deferred until measured corpus latency justifies it.

---

## 4. Checks & Exact Outcomes

| Check | Command | Exit | Outcome |
|---|---|---|---|
| `ruff check` | `.\.venv\Scripts\ruff.exe check backend/app/database/ backend/app/memory/vector_store.py backend/migrations/versions/e3f1a9c2b401_pgvector_visual_vectors_v1.py backend/tests/test_pgvector_store.py scripts/verify_e3_pgvector.py` | `0` | All checks passed |
| Populated PG migration & `EXPLAIN` | `.\.venv\Scripts\python.exe scripts/verify_e3_pgvector.py` | `0` | `200` rows, `p50=6.481 ms`, `p95=7.509 ms`, populated `downgrade -> upgrade` passed |
| `pytest` (live PG 17 + SQLite + contracts) | `.\.venv\Scripts\python.exe -m pytest backend/tests/test_pgvector_store.py backend/tests/test_semantic_encoder.py vision/tests/test_a3_registry.py vision/tests/test_contracts.py -v` | `0` | **`14 passed, 2 skipped`** (Torch smokes skipped in host `.venv`; PG migration roundtrip, duplicate write, dimension mismatch, FK cascade/restrict, model isolation, and NumPy/OpenCLIP parity all passed) |

---

## 5. Remaining Integration Dependencies

- Add deferred FKs from `visual_vectors_v1` to `recordings.id` (**B.3**), `visual_segments.id` (**E.2**), and `visual_observations.id` (**D.4/E.2**) once those tables land.
- Wire `J.1` RBAC `authorized_source_ids` resolution and `E.2` periodic indexing / `E.4` backfill + ANN/HNSW cutover in their respective milestones.
