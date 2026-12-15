# FrameFlux — Intelligence in every stream

Open-source, local-first real-time video intelligence and continuous machine perception platform.

FrameFlux transforms continuous video streams (demo clips, local files, webcams, screen shares) into structured, searchable, and actionable temporal events using a decoupled **Media / Intelligence / Control** architecture.

## Implemented Capabilities

- **Standalone Computer Vision Engine (`vision/`)**: Typed `DetectorAdapter` interface (`MobileNetSSDAdapter` verified on CPU, `RFDETRNanoAdapter` implemented for supported PyTorch hosts), `ByteTrackTracker` session association, frame normalization, and `python -m vision process` CLI.
- **Bounded Real-Time Processing (`backend/`)**: FastAPI `/api/v1/*` control plane with a single-slot replaceable frame buffer (`capacity=1`), executor-offloaded inference, WebSocket live event/prediction streaming (`/api/v1/sessions/{id}/live`), and LiveKit room token minting (`/api/v1/sessions/{id}/grant`).
- **Temporal Event Engine**: State machine with confirmation windows, occlusion bridging, coverage-gap interruption, polygon zones, counting lines, and idempotency keys persisted via SQLAlchemy 2 + Alembic (SQLite async local default, PostgreSQL + pgvector ready via `docker-compose.yml`).
- **Visual Memory & Grounded Assistant**: Opt-in private keyframe evidence capture with quota enforcement, hybrid SQL + text search (`/api/v1/search`), and an evidence-grounded assistant (`/api/v1/assistant`) with explicit citations and abstention.
- **Dark-First Developer UI (`app/`)**: 8-route Next.js App Router interface with Overview, Live Monitor (HTML5 `<canvas>` overlays + interactive Zone & Counting Line editor), Streams, Events Explorer (JSON/CSV export), Visual Memory, Video Assistant, Pipelines & Automation Rules, and Settings.

## Architecture

```mermaid
flowchart TB
  subgraph Media["Media Plane"]
    M[Camera / Screen / File] --> P[Original Browser Playback]
    M --> Q[Bounded Latest-Frame Buffer]
  end
  subgraph Intelligence["Intelligence Plane (vision/)"]
    Q --> I[DetectorAdapter + ByteTrack]
    I --> E[TemporalEventEngine]
  end
  subgraph Control["Control Plane (backend/ & app/)"]
    API[FastAPI /api/v1 + WebSocket] --> DB[(SQLite / PostgreSQL)]
    E -->|Confirmed Events| API
    I -->|Transient Predictions| API
    API --> UI[Next.js App Router UI]
  end
```

## Quick Start (Windows PowerShell / Linux / macOS)

### 1. Install Dependencies

**Frontend (Node 20+):**
```sh
npm ci
```

**Python (3.12):**
```sh
python -m venv .venv
# Windows PowerShell: .venv\Scripts\python.exe -m pip install -r requirements.txt
# Linux/macOS: .venv/bin/pip install -r requirements.txt
```
Install backend packages (`sqlalchemy[asyncio]`, `alembic`, `aiosqlite`, `psycopg[binary]`, `livekit-api`, `httpx`, `python-multipart`, `pytest`, `ruff`) and fetch verified baseline assets:
```sh
.venv\Scripts\python.exe fetch_assets.py
.venv\Scripts\alembic.exe upgrade head
```

### 2. Run the Application

Start the FastAPI backend on `127.0.0.1:8123`:
```sh
.venv\Scripts\uvicorn.exe backend.app.main:app --host 127.0.0.1 --port 8123 --no-access-log
```

Start the Next.js frontend on `127.0.0.1:3000`:
```sh
npm.cmd run dev -- -H 127.0.0.1
```

Open **http://127.0.0.1:3000** in Chromium.

### Optional local LiveKit transport

Set `LIVEKIT_URL=ws://127.0.0.1:7880`, `LIVEKIT_API_KEY=frameflux`, and a private
`LIVEKIT_API_SECRET` in the ignored root `.env` (generate with
`python -c "import secrets; print(secrets.token_hex(32))"`). On Docker Desktop
set `LIVEKIT_NODE_IP` to the Windows WSL virtual adapter IPv4 address.
Check it after restarts with PowerShell
`Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias '*WSL*'`.
Use a private host interface reachable by both clients. The signaling port
stays on localhost. Run `docker compose --profile media up -d livekit`
and restart FastAPI after configuration changes.

Open /monitor. The session label changes to LiveKit after a prediction returns.
Sampled JPEG frames and predictions use reliable LiveKit WebRTC data streams.
Session control and event history still use HTTP. If LiveKit is unavailable,
the label shows HTTP/WS. To run the transport test with the app running,
use `npx playwright test livekit.spec.ts` with `TEST_LIVEKIT=1`.

### 3. Standalone Vision CLI

```sh
.venv\Scripts\python.exe -m vision process --input public/demo.mp4 --model mobilenet-ssd --fps 5 --benchmark
```

## Verification & Testing

- **Python unit & integration tests (18 tests):** `.venv\Scripts\python.exe -m pytest -v`
- **Python lint:** `.venv\Scripts\ruff.exe check vision/ backend/`
- **Frontend lint & typecheck & build:** `npm.cmd run lint`, `npx.cmd tsc --noEmit`, `npm.cmd run build`
- **Playwright E2E browser tests (3 tests):** `npx.cmd playwright test`

## Screenshots

- [Overview Dashboard](docs/screenshots/overview.png)
- [Live Monitor with Canvas Detections](docs/screenshots/monitor.png)
- [Mobile Responsive Monitor (390×844)](docs/screenshots/mobile-monitor.png)

## Branching Strategy

`dev` → `staging` → `production` (preserving `main`).

## Security & Privacy Defaults

- Video-only capture (audio disabled by default).
- Continuous recording disabled by default; keyframe evidence is opt-in and quota-bounded.
- Local-first execution with zero mandatory external AI APIs.
