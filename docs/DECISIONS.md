# Architectural Decisions Log

## ADR-001: Inference Backend Compatibility (Verified 2026-12-15)
- **Context:** PRD §29 noted a potential dependency conflict between `inference` and `trackers`.
- **Verified Finding:** Live PyPI metadata on 2026-12-15 confirms `inference==1.10.1` requires `supervision<0.31.0,>=0.30.6` and `pydantic<2.13.0,>=2.8.0`, whereas `trackers==2.7.1` requires `supervision>=0.31.0` and FastAPI uses `pydantic==2.14.4`. Meanwhile, `rfdetr==1.13.2` (Apache-2.0) requires `supervision>=0.29.0` and `pydantic<3,>=2.0`, which is fully compatible with `supervision==0.33.3` and `trackers==2.7.1`.
- **Decision:** Evaluate native `rfdetr` (`RFDETRNano`, Apache-2.0) and ONNX Runtime in the unified `vision/` engine rather than forcing `inference` into the same environment. Keep MobileNet SSD as a lightweight CPU fallback until RF-DETR Nano CPU latency and quality are measured.

## ADR-002: Windows Host Execution & Tooling
- **Context:** Host is Windows with PowerShell execution policy restricting `npm.ps1`, `.venv` Python 3.12.16 (without `pip` module), Node v26.5.1, and no Docker/PostgreSQL/GPU.
- **Decision:** Use `npm.cmd` / `npx.cmd` in PowerShell. Ensure `.venv` has package management (`ensurepip` or `uv`), maintain CPU-first defaults, and design PostgreSQL/LiveKit integrations with clean configuration boundaries plus local SQLite/WebSocket fallback modes so the full application runs natively on Windows without Docker.

## ADR-003: Phase 1 Detector Backend Selection on Windows CPU
- **Context:** Tested `torch==2.15.0+cpu` + `torchvision==0.29.2+cpu` + `rfdetr==1.13.2` and `onnxruntime==1.32.0` on the Windows host.
- **Observed Blocker:** `torch` failed on import with `OSError: [WinError 126] ... Error loading torch\lib\shm.dll` and `onnxruntime==1.32.0` exited with code 1 on import.
- **Decision:** Keep `RFDETRNanoAdapter` implemented in `vision/detection/adapters.py` (with graceful `MissingArtifactError` handling when `torch` DLLs cannot load) for Linux/CUDA/supported hosts, and retain `MobileNetSSDAdapter` (OpenCV DNN, `opencv-python==4.12.0.88`) as the verified, zero-blocker Windows CPU default backend.

