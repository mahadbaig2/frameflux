# Milestone VL.1.2 — Qwen3-VL 2B Colab Smoke Runbook

Status: **READY FOR COLAB EXECUTION (notebook & evidence schema prepared; Antigravity shell has no Colab GPU kernel)**  
FrameFlux Commit: `b77db621a9284e24a8134b21ec6494f10fa55376`  
Notebook: [`ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb`](../../../ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb)

## 1. Pinned Model & Runtime Stack

- **Model:** `Qwen/Qwen3-VL-2B-Instruct`
- **Pinned Revision:** `89644892e4d8` (`Apache-2.0`, architecture `qwen3_vl`)
- **Runtime Path:** PyTorch + Hugging Face `transformers` (`Qwen3VLForConditionalGeneration`, `AutoProcessor`) + `qwen-vl-utils` + `av` + `pydantic` (no Ollama).
- **Approved Fixtures (cleared for Colab):**
  - `aisle-close.mp4` (`taltech-aisle-close-crop`, SHA-256 `373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430`)
  - `timestamp_marker.mp4` (`synthetic-timestamp-marker`, SHA-256 `a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c`, mechanics-only)
  - Do **not** upload unrelated local footage, CVAT credentials, or secrets into Colab.

## 2. Notebook Cell Structure

1. **Cell 1a & 1b — GPU & Environment Check:** Installs `transformers>=4.57.0`, `accelerate>=1.0.0`, `qwen-vl-utils>=0.0.14`, `av>=12.0.0`, `pydantic>=2.0`, `pillow>=10.0.0`; runs `nvidia-smi` and records CUDA, VRAM, disk free space, and package versions.
2. **Cell 2 — Approved Fixture Input:** Resolves `aisle-close.mp4` (or `timestamp_marker.mp4`) via Colab upload or `/content/fixtures/` and enforces exact SHA-256 verification.
3. **Cell 3a & 3b — Ordered Frame Sampling + Qwen3-VL 2B Inference:** Samples up to 6 ordered frames within a `500,000` pixel budget (`pts_us` monotonic check), loads `Qwen/Qwen3-VL-2B-Instruct@89644892e4d8`, runs inference, and validates output against `VL1SmokeObservation` (Pydantic), recording `model_load_s`, `inference_latency_s`, `peak_vram_mb`, and `schema_valid`.
4. **Cell 4 — Compact JSON Evidence Export:** Writes `vl1_qwen3_vl_2b_smoke_evidence.json` and triggers `google.colab.files.download(...)` before runtime disconnect.

## 3. Colab Execution Instructions

1. Open `ml/notebooks/vl1_qwen3_vl_2b_smoke.ipynb` in Google Colab and select a GPU runtime (`T4` or `L4`).
2. Run all cells; upload `.models/warehouse/aisle-close.mp4` when prompted in Cell 2.
3. Save the downloaded `vl1_qwen3_vl_2b_smoke_evidence.json` to close `VL.1.2`.
