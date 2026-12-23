# Milestone OP.2 — Dataset Versioning & Annotation Roundtrip

Status: **IN_PROGRESS (local deterministic DVC-layout & COCO/CVAT roundtrip verified; external `dvc`/`fiftyone`/`cvat_sdk` runtime pending)**
Base `origin/dev` SHA: `0aa54bcf83417ab68e48a26625926070f7ae4131`
Shared Media APIs Reused:
- `backend/app/media/archive.py`: `compute_sha256`
- `ml/datasets/preprocessing/extract.py`: `ExtractedSample`, `extract_samples_from_fixture`

## 1. Implementation (`ml/datasets/validation/roundtrip.py`)

- `build_deterministic_corpus_manifest`: builds a deterministic SHA-256-verified corpus manifest across approved A.3 fixtures (`taltech-camera1`, `taltech-aisle-close-crop`, `smartspaces-warehouse-026-cam0`, `synthetic-timestamp-marker`), yielding identical `manifest_sha256` across repeated runs.
- `dvc_remote_push_pull_restore`: pushes content-addressed objects (`sha256[:2]/sha256[2:]`) to a disposable local DVC-layout remote directory, pulls/restores them, and verifies SHA-256 integrity (`0` mismatches).
- `export_coco_cvat_roundtrip`: exports COCO + FiftyOne/CVAT-compatible JSON (`annotations_coco_cvat.json`) carrying `frameflux_lineage` (`revision_id`, `source_sha256`, `source_pts_us`, `capture_at_utc`, `clock_quality`, `synthetic`, `trajectory_labels`) and verifies immutable `revision_id` and `source_pts_us` preservation on re-import.

## 2. Measured Roundtrip Results & Tool Dependency Gap

- **Tool Availability (`detect_mlops_tools`):** `dvc_cli=false`, `dvc_pkg=false`, `fiftyone_pkg=false`, `cvat_sdk_pkg=false` in the core `.venv` (no DVC remote server, FiftyOne DB, or CVAT service running in this environment).
- **Local Verification (`run_op2_roundtrip` on 4 A.3 fixtures / 60 ML.3 samples):**
  - `corpus_count=4`, `manifest_sha256=c2b55ca2a485a579c6538cdb5e3ebbf39fb61b4828ed2b67e0b3919960bc0525`
  - `pushed_objects=4`, `restored_objects=4`, `checksum_mismatches=0`
  - `annotation_samples_exported=60`, `annotation_samples_reimported=60`, `revision_preserved=true`, `passed=true`
- **Automated Tests:** `.\.venv\Scripts\python.exe -m pytest ml/tests/test_op2_roundtrip.py -v` -> **1 passed**.
- **Smallest Next Action:** Install/provision `dvc`, `fiftyone`, and `cvat` in the isolated Linux/WSL2 MLOps environment and run `dvc push`/`dvc pull` against the configured remote + live CVAT/FiftyOne import/export.
