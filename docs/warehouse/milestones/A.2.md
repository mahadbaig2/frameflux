# Milestone A.2 — Reproduce Build and Tests

Status: PASSED (`A.3` and `S0` remain pending)
Commit / branch: `dev` at `5ef663136ea9a94c017249211e2bd77975921e47` (before A.2 commit)
Prerequisites and actual environment:
- **Host:** Windows, 12th Gen Intel Core i7-1265U (10C/12T), 31.44 GB RAM, no NVIDIA GPU.
- **Tools:** Python `3.12.16` (dedicated test venv `$env:TEMP\frameflux-a2-venv`, `81` packages, `pip check` exit `0`), Node `v26.5.1` / `npm 11.17.0` (`npm.cmd`/`npx.cmd`), Docker `29.10.1` / Compose `v5.8.1`.
- **Containers:** Disposable `pgvector/pgvector:pg17` (`PostgreSQL 17.12`, `vector 1.0.0` available) and isolated `python:3.12-slim` (`mlflow==3.18.2`, `dvc==3.67.1`).

## Existing behavior before change

- `A.1` passed at `5ef663136ea9a94c017249211e2bd77975921e47` and is recorded as `passed` in `docs/warehouse/tracker.yaml`.
- `run.sh` references legacy `vision:app` and `/events`, whereas the current backend entrypoint is `backend.app.main:app` with readiness at `/api/v1/health/ready`.

## Dependency & §20.1 Reconciliation

To keep `docs/warehouse/tracker.yaml` acyclic while preserving §20.1 shared gates:
- **`D.1` vs `ML.6`:** §20.1 lists `C.3, B.4` as hard predecessors for `D.1` and `ML.6` as a co-requisite, while `ML.6` depends on `D.1`. `D.1.depends_on` holds `[C.3, B.4]` and gate `S3` enforces both `D.1` and `ML.6`.
- **`D.3` vs `VL.3`:** §20.1 lists `D.2` as hard predecessor and `ML.6, VL.3, OP.4` as linked packages; `VL.3` is moved to `optional_depends_on` on `D.3` so core search is not blocked on optional VLM work (`S6`).
- **`I.2` vs `ML.12`:** §20.1 lists `I.1, F.5` as hard predecessors for `I.2` and `ML.12` as co-requisite, while `I.3` depends on `I.2` and `ML.12` depends on `I.3`. `I.2.depends_on` holds `[I.1, F.5]` and gate `S8` enforces `I.1–I.5` and `ML.12`.
- **`K.1`/`K.2` vs `ML.13`:** §20.1 lists `A.3, ML.9` (for `K.1`) and `J.3, J.4, B.4` (for `K.2`) as hard predecessors, while `ML.13` depends on `K.1`. `ML.13` is enforced at `K.3` and gate `S10`.

## Manifest & Artifact Checksums (SHA-256)

- `package.json`: `6FAA343A24587B4C99C4C9317EC31E91A3AAF5B030774FD743E598288889CA3F`
- `package-lock.json`: `0B9B0A089211C2001EDE7867DDFFBB7AEDA4612B0DD805AF6ADBD533F34006D7`
- `requirements.txt`: `52A35D135706DB865CBF567BBF938BC002A1A20B6EBD0B6068C5C50AEF0B40AD`
- `requirements-dev.txt`: `D4F28B5539E89C6E2B842935785B73C5D75BA4A76853C3CA7E25DC0AB0FCA3C2`
- `requirements-warehouse.txt`: `D724C8D3AF5ED52EDF4811B23133F66E99B9EA998CB5401C95CF40AF41F2CB6C`
- `public/demo.mp4`: `185F562ED82A874F72CB361DDE93254B64027A0656B304F0CAD7C9B4C7FCBAE6`
- `.models/deploy.prototxt`: `2D180F723B3109E21F8287F6B3C691390D07B60EED998327CD3259FFA0E50608`
- `.models/mobilenet_iter_73000.caffemodel`: `52EED8BE80522C152A17FB56740DE705B79881BDE1A167E0E747310523685FC7`
- `.models/warehouse/loco.onnx`: `3760E6C7DAC8016E6BBF3038487281282380D72F22660FC58A5B42329D4370F8`
- `.models/warehouse/aisle-close.mp4`: `373B00FCD616B646BA61999F6E466F24860D5B6011C2ADB770325FF46C919430`

## Checks Summary

| Check | Outcome | Exit | Details / Original Failure & Rerun |
|---|---|---|---|
| `npm.cmd ci` (workspace) | Failed (env lock) | `-4048` | `EPERM` unlinking `lightningcss.win32-x64-msvc.node` held by existing `node.exe` processes; workspace restored with `npm.cmd install` (`0`). |
| `npm.cmd ci` (isolated `$env:TEMP\frameflux-a2-npm`) | Reproduced | `0` | Clean install of `369` packages from `package-lock.json`. |
| `npm.cmd run lint` | Reproduced | `0` | ESLint passed cleanly. |
| `npx.cmd tsc --noEmit` | Reproduced | `0` | TypeScript strict check passed. |
| `npm.cmd run build` | Reproduced | `0` | Next.js `16.5.1` (Turbopack) production build succeeded. |
| `pip check` + `fetch_assets.py` + `ruff` | Reproduced | `0` | `81` packages, `0` conflicts; assets verified; Ruff passed on `vision/ backend/ benchmarks/`. |
| `pytest -q` | Reproduced | `0` | `40 passed, 1 warning` in `51.51s` against disposable SQLite DB. |
| `alembic upgrade head` (SQLite & PG 17) | Reproduced | `0` | `e405ea7bfb14 -> b067e3fd77c2 -> d182a20f91c4` (`9` tables). PG async R/W failed under default Windows `ProactorEventLoop` and passed (`0`) with `asyncio.SelectorEventLoop`. |
| `uvicorn vision:app` (`run.sh` repro) | Failed (expected) | `3` | `Error loading ASGI app. Attribute "app" not found in module "vision".` Functional run uses `backend.app.main:app` + `/api/v1/health/ready`. |
| `npx.cmd playwright test` (`127.0.0.1:3115`) | Reproduced | `0` | Initial runs failed (`5 failed, 1 skipped, 1 passed`) due to build-time `NEXT_PUBLIC_FRAMEFLUX_WS_HOST` (`8123`) and backend `FRAMEFLUX_ALLOWED_ORIGINS` (`403` WS). After rebuilding with `8135` and allowing `127.0.0.1:3115`, passed (`6 passed, 1 skipped` `livekit.spec.ts`, `14.4s`). |
| `benchmarks.warehouse_eval` | Reproduced | `0` | Saved `.models/warehouse/a2_eval.json` (gitignored): `real-camera-026-0000` (`300` frames, `p95=92.73ms`, `7/12`), `Camera1-full` (`262`, `p95=131.61ms`, `0/2`), `aisle-close-crop` (`60`, `p95=143.29ms`, `3/8`). |
| `benchmarks.warehouse_workflow` | Reproduced | `0` | Saved `.models/warehouse/a2_workflow.json` (gitignored): `55` predictions, `track_id="2"`, simulated `SKU47` scan, `departed_s=6.416667`, `arrived_s=8.208333`, `clip 4.416667..11.208333`. |
| `OP.1` MLflow & DVC smokes (Docker `python:3.12-slim`) | Reproduced | `0` | `mlflow==3.18.2`: logged run `28d891ce8abd468986b431012913dbaf`, registered `frameflux-detector` v1, restarted server and verified `SHA_MATCH: True`. `dvc==3.67.1`: temp Git push/clone/pull SHA-256 match (`7ffb013c...`); missing remote failed explicitly (`exit 1`). |

## Known limitations / deferred scope

- `livekit.spec.ts` remains skipped when a LiveKit server and webcam fixture are not running.
- `ffmpeg`/`ffprobe` and `psql` are absent from the Windows host PATH; `pgvector/pgvector:pg17` ran via Docker (`55432`).
- `A.3` (frozen evaluation splits, synthetic timestamp MP4, 10 pilot queries) and `S0` remain pending.

## Learning explanation

- **Startup & proxy path:** Next.js `rewrites` proxy `/api/v1/*` HTTP requests to `FRAMEFLUX_API_ORIGIN`, but WebSocket `/api/v1/sessions/{id}/live` connects directly to `NEXT_PUBLIC_FRAMEFLUX_WS_HOST` (baked at build time) and is origin-checked against `FRAMEFLUX_ALLOWED_ORIGINS`.
- **Media-to-evidence flow:** `warehouse_workflow.py` uploads MP4s, decodes at 5 Hz in `VisionProcess`, tracks with `SessionTracker`, persists `TemporalEvent` rows, and attaches simulated `SKU47` CSV scans to `object_entered_zone` events for range-playable clip lookup.
- **Reproducibility on Windows:** `psycopg` async requires `asyncio.SelectorEventLoop` on Windows (`ProactorEventLoop` raises `InterfaceError`), and `npm ci` can hit `EPERM` on `.node` binaries if background Node processes lock `node_modules`.

## Next permitted milestone

**A.3 — Fixture and evaluation registry freeze** (after A.2 review).
