# Subagent B — S1 Live-Tool Readiness & VL.1.2 Runtime Inventory

Status: **BLOCKED ON EXTERNAL INFRASTRUCTURE (executable readiness & lineage-verification harness added; live FiftyOne/CVAT & VL.1.2 GPU runtime unprovisioned)**  
Branch: `work/warehouse-b-s1-tools` (from `origin/dev` `a3024e94df0c6a8fb407e2b206bae`)

## 1. OP.2 Live FiftyOne / CVAT Verification

### Host & Project Resource Inspection
- `docker-compose.yml` defines only `postgres` (`pgvector/pgvector:pg17`), `livekit` (`livekit/livekit-server:v1.8`), and `mediamtx` (`bluenviron/mediamtx:v1.22.1`) — no FiftyOne, MongoDB, or CVAT services.
- `docker ps -a` and `docker images` show no FiftyOne or CVAT containers or images on the host.
- `probe_live_tool_readiness()` in `$env:TEMP\frameflux-a2-venv\Scripts\python.exe` reports:
  - `local_json_roundtrip_only: true`
  - `fiftyone_pkg_available: false` (`package:fiftyone` missing)
  - `fiftyone_endpoint_configured: false` (`FIFTYONE_DATABASE_URI|FIFTYONE_SERVER_URI` unset)
  - `cvat_sdk_pkg_available: false` (`package:cvat_sdk` missing)
  - `cvat_host_configured: false` (`CVAT_HOST` unset)
  - `cvat_auth_configured: false` (`CVAT_ACCESS_TOKEN` / `CVAT_USERNAME`+`CVAT_PASSWORD` unset)

### Strict Evidence Separation & Executable Harness
- **Local JSON roundtrip evidence** (`ml/datasets/validation/roundtrip.py` + `ml/tests/test_op2_roundtrip.py`) remains strictly distinct from **live FiftyOne/CVAT evidence**.
- Added `ml/datasets/validation/live_tools.py`, `scripts/warehouse/verify_op2_live_tools.py`, and `ml/tests/test_op2_live_tools.py`:
  - `probe_live_tool_readiness()` reports exact missing packages and endpoints without falling back to local JSON.
  - `verify_lineage_roundtrip_contract()` verifies that `recording_id`, `revision_id`, `source_pts_us`, `origin_pts_us`, `recording_offset_us`, `source_pts_us == origin_pts_us + recording_offset_us`, and exact-frame `playback_ref` linkage (`/api/v1/recordings/{recording_id}/frame?offset_us={recording_offset_us}`) survive tool handoffs unchanged.
  - `run_live_fiftyone_roundtrip()` and `run_live_cvat_roundtrip()` raise `LiveToolUnavailableError` when packages/endpoints are absent, and are ready to execute against live servers via:
    ```powershell
    python scripts/warehouse/verify_op2_live_tools.py --mode roundtrip --manifest tests/fixtures/warehouse/manifest.json --work-dir .tmp-b/op2_live
    ```

### DVC Local Restore Credit & Shared Remote Scope
- **PR #21 local DVC restore evidence credited:** Real `dvc 3.67.1` push/pull/restore against an isolated local remote verified `5 files pushed`, `5 files fetched and 4 files added`, and `0` SHA-256 mismatches across all 4 A.3 fixtures (`Camera1.mp4`, `aisle-close.mp4`, `real-camera-026-0000.mp4`, `timestamp_marker.mp4`).
- **Shared remote scope:** A shared team DVC object-store remote (e.g., S3/MinIO) is only required where PRD/Spec calls for multi-host sync; single-host local DVC evidence is already complete.

## 2. VL.1.2 Runtime & Asset Inventory

### Exact Candidate Requirements (`docs/warehouse/milestones/A.1.md`)
- Primary candidate: `Qwen/Qwen3-VL-2B-Instruct` (revision `89644892e4d8`, `Apache-2.0`, `qwen3_vl`).
- Secondary candidate: `Qwen/Qwen3-VL-4B-Instruct` (revision `ebb281ec70b0`, `Apache-2.0`, `qwen3_vl`).
- `Qwen/Qwen3-VL-8B-Instruct` remains excluded for interactive CPU/low-VRAM verification.

### Observed Host State
- `nvidia-smi`: not available on PATH (no NVIDIA GPU on Windows host).
- `wsl --list --verbose`: lists only `docker-desktop` (WSL2, Running); no Linux/WSL2 GPU distribution is provisioned.
- Python packages: `$env:TEMP\frameflux-a2-venv` has no `torch`/`transformers`; main `.venv` has only `torch==2.15.0+cpu` and `torchvision==0.29.2+cpu` (no `transformers`, `qwen-vl-utils`, `vllm`, or CUDA).
- Model weights: `.models/warehouse/` contains no `Qwen3-VL-2B-Instruct` or `Qwen3-VL-4B-Instruct` weights (only `loco.onnx`, `rtdetr.onnx`, and A.3 MP4 fixtures in the primary repo).

### Smallest Concrete Request to Unblock `VL.1.2`
- **Model:** `Qwen/Qwen3-VL-2B-Instruct` (`89644892e4d8`, Apache-2.0) first, then `Qwen/Qwen3-VL-4B-Instruct` (`ebb281ec70b0`, Apache-2.0).
- **VRAM / Compute:** 1x Linux/WSL2 GPU host with `>= 8–16 GB` VRAM (e.g., RTX 3060/4060/T4/L4), or `>= 32 GB` RAM Linux/WSL2 CPU runner for offline `2B` smoke only.
- **Environment:** Isolated Linux/WSL2 or Docker Linux container with CUDA + PyTorch + `transformers` (`qwen3_vl` support) + `qwen-vl-utils` + `av`/`decord`.
- **Expected Run Length:** ~5–15 minutes for weight prefetch + `aisle-close.mp4` image/clip smoke (measuring load time, peak VRAM/RSS, p50/p95 latency, Pydantic JSON schema validity, and ordered multi-frame processing).
