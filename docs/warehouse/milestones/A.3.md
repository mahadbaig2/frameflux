# Milestone A.3 — Fixture and Evaluation Registry (`ML.1` + `ML.2` + `A.3`)

Status: PASSED (`S0` remains pending for review)
Commit / branch: `dev` at `497dad33de24bfb8f2421a9b14543f4938f62583` (before A.3 commit)
Prerequisites and actual environment:
- **Host:** Windows, i7-1265U CPU, 31.44 GB RAM, Python `3.12.16` (`$env:TEMP\frameflux-a2-venv`), Docker `29.10.1` (`alpine:3.20` with `ffmpeg 6.1.1` / `ffprobe 6.1.1`).

## Existing behavior & A.2 follow-up audit

- **A.2 follow-up command (`exit 1`):** The ad-hoc `urllib` snippet sent JSON (`{"csv": ...}`) to `POST /api/v1/warehouse/scans` and received `HTTP 422` because the endpoint expects `multipart/form-data` (`files={"file": ...}`).
- **Actual verified evidence in `benchmarks/warehouse_workflow.py` (`WORKFLOW_EXIT:0`):**
  - **Duplicate CSV import:** verified (`assert (await post("/api/v1/warehouse/scans", files=files))["repeated"] == 1`, line 70).
  - **SKU48 no-match:** verified (`assert not (await post("/api/v1/warehouse/movements", json={**query, "question": "SKU48"}))["matches"]`, line 76).
  - **HTTP `206` Range access:** verified (`assert probe.status_code == 206 and probe.content == clip.read(32)`, lines 77–79).
- **Carried-forward A.2 limitations:** Legacy `run.sh` (`vision:app` / `/events`) fails (`exit 3`); `tests/e2e/livekit.spec.ts` is skipped when LiveKit + webcam are absent.

## Deliverables & Artifact Hashes

| Artifact | Purpose | SHA-256 / Notes |
|---|---|---|
| `ml/datasets/manifests/sources.yaml` | `ML.1` provenance, split permissions (`retrieve/evaluate/redistribute/train`), weight vs. footage review, quarantines | Quarantines `imageai-traffic-demo`; marks `loco.onnx` (`AGPL-3.0`) benchmark-only |
| `ml/configs/taxonomy.yaml` | `ML.2` 10-class warehouse taxonomy + source mappings + `unknown`/`ignore` policies | Preserves original labels |
| `tests/fixtures/warehouse/manifest.json` | `A.3` fixture manifest (`4` fixtures with SHA-256, duration, FPS, group, parent, transform) | All checksums verified |
| `ml/datasets/manifests/splits.json` | `ML.2` frozen group-aware splits (`v1.0.0`) | `baccccd622bcb1bc450dd912d41a8ead7ccfad2164e16ba2cbd787bdbe05b15b` |
| `tests/fixtures/warehouse/pilot_queries.json` | `10` scored pilot queries across all 10 required categories | `0389a2b0854bec40fb5c191369a66ec93795c470c85c4f7d8871f23d59d9a628` |
| `scripts/generate_timestamp_marker.py` | Deterministic synthetic timestamp + color marker generator & PyAV boundary verifier | Uses `alpine:3.20` FFmpeg `6.1.1` |
| `scripts/validate_warehouse_registry.py` + `vision/tests/test_a3_registry.py` | Schema, taxonomy, ancestor grouping, duplicate, split-leakage, query, and tracker DAG checks | Executed in `pytest` |

## Synthetic Timestamp Marker MP4 (`.models/warehouse/timestamp_marker.mp4`)

- **Command:** `python scripts/generate_timestamp_marker.py --docker`
- **Codec / Format:** `h264` (`libx264`, `crf=18`, `yuv420p`), `640x360`, `24/1` FPS, `10.0` s duration, `5` 2-second color bands (`red`, `green`, `blue`, `yellow`, `cyan`) + `drawtext` `pts` & `frame` overlay.
- **SHA-256 (this run):** `a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c` (gitignored; x264 bitstream hashes may vary across encoder builds, so functional timestamp/color checks verify parity).
- **Boundary probe:** `10/10` boundary frames (`0.0s, 1.958s, 2.0s, 3.958s, 4.0s, 5.958s, 6.0s, 7.958s, 8.0s, 9.958s`) decoded within `<= 0.041767s` tolerance and matched expected center RGB markers.

## Split & Query Summary

- **Frozen Splits (`splits.json` v1.0.0):**
  - `dev`: `2` fixtures (`grp_taltech_cam1`: `taltech-camera1`, `taltech-aisle-close-crop`), `5` annotated frames.
  - `val`: `1` fixture (`grp_smartspaces_026_cam0`: `smartspaces-warehouse-026-cam0`), `4` annotated frames.
  - `synthetic_mechanics`: `1` fixture (`grp_synthetic_marker`: `synthetic-timestamp-marker`), `10` boundary checks.
  - `test`: `0` fixtures (`held_out_test_shortfall: true`; `K.1` / `S10` remains open until independent real warehouse cameras are cleared).
  - `exact_sha256_duplicates`: `0`; `group_overlaps_across_splits`: `0`.
- **Pilot Queries (`pilot_queries.json`, 10 total):**
  - `7` `verified_from_reference`, `1` `verified_from_replay_and_video` (`q03`), `1` `verified_from_replay_and_video` (`q06`), `1` `verified_simulated_scan` (`q10` SKU47), `1` `planned_gap_case` (`q09` out-of-coverage 120–180s).
- **Why Split Leakage Invalidates Benchmarks:** Placing `taltech-aisle-close-crop` in `test` while `taltech-camera1` is in `dev` would evaluate on the exact same frames and camera geometry used to tune the crop and thresholds, inflating recall/IDF1 and hiding generalization failures on unseen cameras.

## Gate `S0` Criteria Status (Left Pending for Review)

| Criterion | Status | Evidence & Scope |
|---|---|---|
| `A.1` Repository inventory & tracker | Passed | `5ef663136ea9a94c017249211e2bd77975921e47` |
| `A.2` Build, tests, DB migrations, replays | Passed (with documented limits) | `497dad33de24bfb8f2421a9b14543f4938f62583` (`run.sh` legacy fail; `livekit.spec.ts` skipped) |
| `OP.1` Environment & MLflow/DVC smokes | Passed (containerized smoke) | `mlflow==3.18.2` + `dvc==3.67.1` verified in isolated `python:3.12-slim` Docker container |
| `ML.1` Provenance & license review | Passed (for provisioned corpus) | `sources.yaml` (`test` held-out cameras pending `ML.1.2/B.1`) |
| `ML.2` Taxonomy & frozen group splits | Passed (with `test` shortfall) | `taxonomy.yaml`, `splits.json` (`0` duplicates, `0` group overlap) |
| `A.3` Timestamp fixture & 10 pilot queries | Passed | `manifest.json`, `pilot_queries.json`, `generate_timestamp_marker.py` |

## Next permitted milestone

Review and close **`S0`**, then proceed to **`B.1`**, **`C.1`**, or **`E.1`** per §20.6.
