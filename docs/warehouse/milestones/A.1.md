# Milestone A.1 — Repository Reconnaissance and Baseline Inventory

Status: IN_PROGRESS (ready for A.1 review checkpoint; `S0` remains pending)
Commit / branch: `dev` at `7bb2f31c650693a6f38712e29c595a80a14099dc` (before A.1 commit)
Prerequisites and actual environment: Windows host, i7-1265U CPU (no NVIDIA GPU), 31.44 GB RAM, Python `3.12.16` (`.venv`), Node `v26.5.1` / `npm 11.17.0`, Docker `29.10.1` / Compose `v5.8.1`, `ffmpeg`/`psql` unavailable on PATH.

## Existing behavior before change

- `FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md` (Rev 4.0) audited `3688c245ae8fb2224a31c216c846007d70c92b8a`.
- Remote `dev`, `staging`, and `production` all sit at `7bb2f31c650693a6f38712e29c595a80a14099dc` (+3 spec-only commits, zero code changes vs `3688c24`). `main` remains at `52ea847`.

## Design decision and deliverables

No application code, ORM schemas, dependency installations, or live deployments were altered in A.1. Produced the five A.1 reconnaissance and planning artifacts:

1. `docs/warehouse/baseline.md` — Git state, source inventory, recorded-file & SKU47 traces, P0 gap map, and spec audit reconciliation.
2. `docs/warehouse/compatibility.md` — Observed host tooling, dependency manifests/isolation notes, env var names, artifact hashes, and exact A.2 commands.
3. `ml/datasets/manifests/sources.yaml` — ML.1 asset inventory separating referenced repo assets from upstream candidates, with SHA-256 hashes, licenses, and A.3 questions.
4. `docs/warehouse/tracker.yaml` — Revision 4 §20.1/§20.2 unified tracker for SYS, ML, VL, OPS, and shared gates `S0–S10`.
5. `docs/warehouse/milestones/A.1.md` — This milestone report and VL.1 candidate registry.

## VL.1 Candidate Registry (Prerequisites)

| Candidate | Hugging Face Revision & License | Runtime Candidates | Host Fit & Video Support Uncertainty |
|---|---|---|---|
| `Qwen/Qwen3-VL-2B-Instruct` | `89644892e4d8`, `Apache-2.0` (`qwen3_vl`) | `transformers`/PyTorch (Linux/WSL2/Docker); quantized GGUF CPU spike | Fits 31.44 GB host RAM on CPU; **GGUF multi-frame/video support is unverified** until tested in VL.1.2. |
| `Qwen/Qwen3-VL-4B-Instruct` | `ebb281ec70b0`, `Apache-2.0` (`qwen3_vl`) | `transformers`/PyTorch (Linux/WSL2/Docker) | Heavier CPU latency on i7-1265U; benchmarked only after 2B smoke. |
| `Qwen/Qwen3-VL-8B-Instruct` | Excluded on current host | — | Excluded: CPU-only host without GPU/VRAM makes 8B impractical for interactive verification. |

- **Current Assistant Audit:** `backend/app/api/evidence.py:grounded_assistant` is a deterministic keyword matcher over the latest 100 `TemporalEvent` rows with an explicit mechanical-fault abstention policy (no VLM/LLM).
- **Planned Isolated VL.1.2 Smoke Test:** Run in an isolated environment (WSL2/Docker Linux) against approved image + clip fixtures (`aisle-close.mp4`), recording load time, peak RSS/VRAM, p50/p95 latency, Pydantic JSON schema validity, and whether ordered multi-frame inputs are actually processed. Basic SQL/RRF retrieval remains the fallback if VLM is unavailable.

## Commands executed (read-only validation)

- `git status --short; git fetch --all --prune; git ls-remote origin ...` — verified `dev/staging/production` at `7bb2f31`, `main` at `52ea847`, working tree has only CRLF/LF diffs (`git diff -w --stat` empty).
- `git diff --stat 3688c24..7bb2f31` — verified only `FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md` changed.
- `node --version; npm.cmd --version; .venv\Scripts\python.exe --version; docker --version; docker compose version` — recorded exact host versions.
- YAML & tracker DAG validation on `docs/warehouse/tracker.yaml` and `ml/datasets/manifests/sources.yaml` (see checks below).
- **Deferred to A.2:** `npm ci`, `lint`, `tsc`, `next build`, `alembic upgrade head`, `pytest`, Playwright E2E, `warehouse_eval`, `warehouse_workflow`, and `OP.1` MLflow/DVC smoke tests.

## Known limitations / blockers for A.2

- `ffmpeg` and `psql` are not installed on the Windows host PATH (Docker `29.10.1` / Compose `v5.8.1` is available for containerized Postgres/LiveKit/MediaMTX).
- `torch==2.15.0+cpu` failed with `WinError 126` (`shm.dll`) on native Windows in prior sessions; ML/VLM/MLflow/DVC stacks should be isolated in WSL2/Docker Linux.

## Learning explanation

- **Data flow:** Recorded MP4s enter via `POST /api/v1/uploads` (`.data/uploads/{id}.mp4`), attach to a `StreamSession` via `POST /sessions/{id}/media`, decode in `VisionProcess` (`cv2.VideoCapture`), run `VisionEngine.process_frame()` (`DetectorAdapter` → `SessionTracker` → `TemporalEventEngine`), and persist `TemporalEvent` + `EventEvidence`. SKU search joins `WarehouseScan` to a `TemporalEvent` origin entry and walks same-session/same-track/same-class events to a destination entry.
- **Concrete trade-off:** Isolating `VisionProcess` per session protects the FastAPI event loop from blocking inference and native crashes, at the cost of per-session model load overhead and IPC serialization.
- **Observed failure mode:** Event-linked evidence only captures frames when a temporal event fires (`save_evidence=True`), so stationary objects without transitions are invisible to search until periodic scene indexing (Milestone E) is added.

## Next permitted milestone

**A.2 — Reproduce build and tests** (after A.1 review).
