# FrameFlux Testing Strategy & Results

## Test Commands

- **Python unit & integration tests:** `.venv\Scripts\python.exe -m unittest -v` (migrating to `pytest` in Phase 1)
- **Frontend lint:** `npm.cmd run lint`
- **Frontend typecheck:** `npx.cmd tsc --noEmit`
- **Frontend production build:** `npm.cmd run build`

## Test Run Log

### Phase 0 Baseline Validation — 2026-12-15
- **Environment:** Windows, Python 3.12.16 (`.venv`), Node v26.5.1, i7-1265U CPU
- **Asset checksums (`.venv\Scripts\python.exe fetch_assets.py`):** 3/3 verified (`deploy.prototxt`, `mobilenet_iter_73000.caffemodel`, `public/demo.mp4`).
- **Python tests (`.venv\Scripts\python.exe -m unittest -v`):** 2 passed, 0 failed, 0 skipped in 0.353s (`test_occlusion_and_loss`, `test_real_model_and_tracking`).
- **ESLint (`npm.cmd run lint`):** Passed (0 errors).
- **TypeScript (`npx.cmd tsc --noEmit`):** Passed (0 errors).
- **Production build (`npm.cmd run build`):** Passed (`next build` 16.5.1 Turbopack, static `/` and `/_not-found`).
- **Live servers:** Verified HTTP 200 on `http://127.0.0.1:3000/` and `http://127.0.0.1:8123/events`.
- **Browser DevTools subagent:** Blocked (`DevToolsActivePort` not enabled on user Chrome profile). Playwright `1.66.0` with installed Chrome (`C:\Program Files\Google\Chrome\Application\chrome.exe`) will be used for automated browser E2E verification.
