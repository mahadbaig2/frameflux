# FrameFlux Architecture

## Milestone 1 runtime

The monitor publishes camera or screen video only. LiveKit routes the selected
track to a child process. Its SDK queue and latest-frame queue each have capacity
one. A single executor call runs detection, tracking and event evaluation. The
API persists results and broadcasts metadata. File inputs bypass LiveKit and
follow browser playback offsets using a server-side decoder. A new session
resets the decoder, tracker and event clock after seek or reconnect.

## Historical baseline (Phase 0)

The initial prototype consists of two processes:
1. **Next.js Frontend (`app/page.tsx`)**: Single client component handling video playback, `<canvas>` JPEG frame extraction (max 640px), sequential HTTP `POST /vision/frame` polling, DOM bounding box overlays, and event history display. Next.js proxies `/vision/*` to `http://127.0.0.1:8123/*`.
2. **FastAPI Backend (`vision.py`)**: Single-file service running OpenCV DNN MobileNet SSD (20 VOC classes) + `trackers.ByteTrackTracker` synchronously inside request handlers, persisting up to 500 `Appeared` / `Lost sight` rows in `events.sqlite`.

## Target Three-Plane Architecture

```mermaid
flowchart TB
  subgraph Media["Media Plane"]
    M[Camera / Screen / File / RTSP] --> T[LiveKit SFU or File Decoder]
    M --> P[Original Browser Playback]
  end
  subgraph Intelligence["Intelligence Plane (vision/ & semantic/)"]
    Q[Bounded Latest-Frame Buffer] --> I[Detector Adapter + ByteTrack]
    I --> E[Temporal Event State Machine]
    E --> MEM[Selective Visual Memory & Embeddings]
  end
  subgraph Control["Control Plane (backend/ & app/)"]
    API[FastAPI /api/v1 + WebSocket] --> DB[(PostgreSQL + pgvector)]
    API --> UI[Next.js App Router UI]
  end
  T --> Q
  API -->|Session Policy| Q
  E -->|Committed Events| API
  I -->|Transient Predictions| API
```

### Key Architectural Boundaries
- **Media Plane**: Video playback never blocks on AI inference. Browser previews local media directly.
- **Intelligence Plane (`vision/`)**: Pure Python package independent of HTTP/FastAPI/database. Accepts upright RGB `uint8` frames with explicit timestamps and returns versioned `PredictionFrame` and `TemporalEvent` contracts.
- **Control Plane (`backend/` + `app/`)**: Owns source registration, session lifecycle, configuration revisions, durable event persistence, evidence retention, and WebSocket/REST delivery.
