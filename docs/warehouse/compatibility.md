# FrameFlux Warehouse — Compatibility & Environment Inventory (`OP.1` / `A.1`)

**Inspection Date:** 2026-12-18
**Host OS:** Windows (12th Gen Intel Core i7-1265U, 10 cores / 12 logical processors, 31.44 GB RAM, C: ~167 GB free, D: ~157 GB free)

---

## 1. Observed Host Tooling vs. Repo Declarations

| Tool / Component | Observed on Host | Declared in Repo | Notes |
|---|---|---|---|
| Python (`.venv`) | `3.12.16` | `pyproject.toml` (`target-version = "py312"`) | Active venv at `.venv\Scripts\python.exe` |
| Node.js / npm | `v26.5.1` / `11.17.0` (`npm.cmd`) | `package.json`, `.github/workflows/ci.yml` (`node 24`) | PowerShell execution policy blocks `npm.ps1`; use `npm.cmd` / `npx.cmd` |
| Docker / Compose | `Docker 29.10.1` / `Compose v5.8.1` | `docker-compose.yml` (`pgvector:pg17`, `livekit:v1.8`) | Installed on host; not started during A.1 |
| FFmpeg / ffprobe | **Unavailable on PATH** | Spec B.1/B.3 (`ffmpeg`, `ffprobe`) | PyAV (`av==19.1.0`) is installed in `.venv` |
| PostgreSQL (`psql`) | **Unavailable on PATH** | `psycopg[binary]==3.3.10`, `pgvector/pgvector:pg17` | Local dev defaults to `sqlite+aiosqlite:///./frameflux.db` |
| NVIDIA GPU / Driver | **Unavailable** (`nvidia-smi` missing) | CPU-first default | No CUDA device on this host |

---

## 2. Dependency Manifests & Lock Status

- **Frontend:** `package.json` + `package-lock.json` (`next@16.5.1`, `react@19.3.1`, `lucide-react@^1.91.0`, `tailwindcss@4.3.3`, `@playwright/test@1.66.0`, `typescript@^5`, `eslint@^10`).
- **Python Core (`requirements.txt`):** Pinned exact versions (`fastapi==0.168.1`, `uvicorn==0.57.0`, `opencv-python==4.12.0.88`, `supervision==0.33.3`, `trackers==2.7.1`, `av==19.1.0`, `pydantic==2.14.4`, `sqlalchemy[asyncio]==2.1.10`, `alembic==1.20.1`, `aiosqlite==0.22.1`, `psycopg[binary]==3.3.10`, `livekit==1.3.0`, `livekit-api==2.0.1`, `scipy==1.18.1`, `numpy==2.2.6`).
- **Python Dev (`requirements-dev.txt`):** `httpx==0.29.0`, `psutil==7.2.2`, `pytest==9.2.0`, `ruff==0.17.7`, `websockets==17.4`.
- **Python Warehouse (`requirements-warehouse.txt`):** `onnxruntime==1.32.0` (verified working in `.venv` and isolated `$env:TEMP\frameflux-a2-venv`).
- **OP.1 Isolated Linux MLOps Smoke (`python:3.12-slim` Docker):** Verified `mlflow==3.18.2` (SQLite backend + `--serve-artifacts` + model registry + restart persistence) and `dvc==3.67.1` (local filesystem remote push/pull + explicit missing-remote failure).
- **Missing / Unpinned / Isolation Notes:**
  - No `uv.lock` or `ml/pyproject.toml` exists yet.
  - `torch==2.15.0+cpu` previously failed on this Windows host (`WinError 126` on `shm.dll`); therefore ML/training/VLM/OpenCLIP/MLflow/DVC/FiftyOne/CVAT dependencies must live in a separate isolated environment (or WSL2/Docker Linux container) so the core API `.venv` remains stable.
  - `inference==1.10.1` conflicts with `trackers==2.7.1` (`supervision<0.31.0` vs `>=0.31.0`); any Roboflow Inference Server must run in an isolated Docker container or separate venv.
  - **Windows Gotchas Observed in `A.2`:** (1) `psycopg` async requires `asyncio.SelectorEventLoop` on Windows (`ProactorEventLoop` raises `InterfaceError`); (2) `npm ci` fails with `EPERM` on `lightningcss.win32-x64-msvc.node` if existing `node.exe` processes lock `node_modules`; (3) isolated-port Playwright runs require building with `NEXT_PUBLIC_FRAMEFLUX_WS_HOST` and starting the backend with matching `FRAMEFLUX_ALLOWED_ORIGINS`.

---

## 3. Environment Variable Names & Artifact Hashes

- **Defined in `.env.example` / `backend/app/core/config.py` / `next.config.ts`:**
  - `FRAMEFLUX_HOST`, `FRAMEFLUX_PORT`, `FRAMEFLUX_DATABASE_URL`, `FRAMEFLUX_EVIDENCE_DIR`, `FRAMEFLUX_UPLOADS_DIR`, `FRAMEFLUX_MAX_UPLOAD_BYTES`, `FRAMEFLUX_MAX_EVIDENCE_BYTES`, `FRAMEFLUX_EVENT_RETENTION_DAYS`, `FRAMEFLUX_EVIDENCE_RETENTION_DAYS`, `FRAMEFLUX_DEFAULT_MODEL`, `FRAMEFLUX_DEFAULT_DEVICE`, `FRAMEFLUX_MAX_SESSIONS`, `FRAMEFLUX_ALLOWED_ORIGINS`, `FRAMEFLUX_API_ORIGIN`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `POSTGRES_PASSWORD`.
- **Pinned Artifact Checksums:**
  - `public/demo.mp4`: `185f562ed82a874f72cb361dde93254b64027a0656b304f0cad7c9b4c7fcbae6`
  - `.models/deploy.prototxt`: `2d180f723b3109e21f8287f6b3c691390d07b60eed998327cd3259ffa0e50608`
  - `.models/mobilenet_iter_73000.caffemodel`: `52eed8be80522c152a17fb56740de705b79881bde1a167e0e747310523685fc7`
  - `.models/warehouse/loco.onnx`: `3760e6c7dac8016e6bbf3038487281282380d72f22660fc58a5b42329d4370f8`

---

## 4. Exact Commands for Milestone `A.2` (To Run Next)

> **Note:** Use a disposable DB (`FRAMEFLUX_DATABASE_URL`) and separate upload/evidence directories so existing user data is never modified.

```powershell
# 1. Frontend checks
npm ci
npm.cmd run lint
npx.cmd tsc --noEmit
npm.cmd run build

# 2. Python environment & asset verification
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe fetch_assets.py
.venv\Scripts\ruff.exe check vision/ backend/ benchmarks/

# 3. Disposable DB migrations & pytest
$env:FRAMEFLUX_DATABASE_URL = 'sqlite+aiosqlite:///./.models/warehouse/a2_test.db'
$env:FRAMEFLUX_UPLOADS_DIR = '.models/warehouse/a2_uploads'
.venv\Scripts\alembic.exe heads
.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\python.exe -m pytest -q

# 4. Browser E2E & Warehouse replay (requires local backend + frontend)
npx.cmd playwright test
.venv\Scripts\python.exe -m benchmarks.warehouse_eval --out .models/warehouse/a2_eval.json
.venv\Scripts\python.exe -m benchmarks.warehouse_workflow --api http://127.0.0.1:8125 --video .models/warehouse/aisle-close.mp4
```
