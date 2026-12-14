# Changelog

All notable changes to FrameFlux will be documented in this file.

## [0.2.0-phase1] - 2026-12-15
### Added
- Standalone `vision/` package (`vision.contracts`, `vision.processing`, `vision.detection`, `vision.tracking`, `vision.events`, `vision.engine`, `vision.cli`).
- Shared TypeScript contracts in `types/contracts.ts` matching `vision/contracts/schemas.py`.
- `RFDETRNanoAdapter` and `MobileNetSSDAdapter` behind typed `DetectorAdapter` interface.
- `TemporalEventEngine` with tentative/confirmed/missing/lost/interrupted state machine, polygon zones, counting lines, and idempotency keys.
- `python -m vision process` CLI with JSON export, annotated MP4 export, and benchmark mode.
- 14 automated `pytest` tests in `vision/tests/` covering synthetic geometry, temporal rules, contracts, and CLI integration.


## [0.1.0-phase0] - 2026-12-15
### Added
- Phase 0 engineering documentation suite (`docs/IMPLEMENTATION_STATUS.md`, `docs/ROADMAP.md`, `docs/ARCHITECTURE.md`, `docs/TESTING.md`, `docs/BENCHMARKS.md`, `docs/KNOWN_LIMITATIONS.md`, `docs/DECISIONS.md`).
- Baseline CPU benchmark measurements on `public/demo.mp4` (65.72 ms mean, 70.75 ms p95, 15.2 max FPS on i7-1265U).
- Verified upstream PyPI compatibility for `rfdetr==1.13.2`, `supervision==0.33.3`, `trackers==2.7.1`, `livekit==1.3.0`, and `onnxruntime==1.32.0`.
