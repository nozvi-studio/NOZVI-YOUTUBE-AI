# Branch KB Delta — `feat/phase2-backend`

- **Branch:** `feat/phase2-backend`
- **Parent Branch:** `feat/phase1-backend` (inherits `.kb-delta/feat-phase1-backend.md` and `.kb-delta/feat-phase0-fe-catchup.md`; all three phases are still uncommitted in the same working tree)
- **Date:** 2026-12-14
- **Status:** Implemented & verified locally (unmerged, uncommitted). Alembic `0026` applied to the shared Supabase DB on 2026-12-14 (head = `0026_dub_tasks_render_overrides`); local SQLite column added automatically.
- **Scope:** Roadmap Phase 2 full stack (2.1, 2.2, 2.3 BE + FE + per-video Hardsub removal toggle).
- **API contract:** `docs/api/phase2-render-contract.md`

---

## 1. Summary of Changes

### 2.1 Hardsub AI inpainting (GPU sidecar + fallback)
- New sidecar `scripts/inpaint_server.py` (`127.0.0.1:8883`, isolated venv, `requirements-inpaint.txt`, `bootstrap.ps1 -Extras inpaint`):
  - Processes only the subtitle band (+ `INPAINT_CONTEXT_RATIO` context) to keep VRAM low, then overlays only the mask rectangle back; original audio copied.
  - Engines: `propainter` (official repo CLI via `INPAINT_PROPAINTER_DIR` / `INPAINT_PROPAINTER_CMD`), `sttn` (`INPAINT_STTN_CMD` template), `opencv` (CPU `cv2.inpaint` Telea, only when `allowCpuFallback` or explicitly requested).
  - GPU engines need `INPAINT_MIN_VRAM_GB` free VRAM, else HTTP 503 `{"detail": {"code": "insufficient_vram", ...}}`.
  - Endpoints: `GET /health`, `POST /inpaint` (shared disk), `POST /inpaint/upload` (remote; MP4 body response).
- New client `services/video_inpaint.py`: mask rect from `marginBottomPct`/`maskHeightPct` in source pixels, cache `data/<video>/<video>.inpaint.<sha1-10>.mp4` (shared by all markets), local mode holds the `gpu_compute` lane.
- `video_renderer`: `maskMode` accepts `"inpaint"` + `inpaintFallback` (`blur`|`box`). `resolve_inpaint_plan()` swaps input 0 for the clean video (`maskMode` -> `none`) or falls back; the job finishes `ready` with a Vietnamese `message` explaining the fallback. Worker stage `inpainting` at 71% (state stays `mixing`). Quick preview never starts inpainting (uses cache or `fallback:not_cached`).
- `GET /render/capabilities` adds `supportsGpuInpaint` (local `hardware_policy` probe) and `inpaint*` sidecar fields.
- Disk cleaner: new manual-only category `inpaint_cache`.

### 2.2 Deep clean + original dialogue level
- `scripts/audio_sep3_server.py`: optional `dialogue.m4a` stem (only when RoFormer really separated vocals) and `deepClean`: PANNs CNN14 SED speech-bleed gate on music/SFX (`speech_gate_gain`, default threshold 0.35, depth 18 dB) + DeepFilterNet on the dialogue stem. Missing packages are skipped and reported in `cleanup`.
- `audio_separator_3stem`: `ThreeStemPaths.dialogue_path/meta_path`, `<video>.sep3.json` meta, `has_cached_3stem(deep_clean=)` (keyed on `deepCleanRequested` to avoid endless re-separation when the sidecar lacks the packages), stale dialogue stems removed when a new run produces none.
- New config `originalDialogueGainDb` (-40..0 dB, `null` = off) = 4th mixer slider. Source priority: sidecar dialogue stem -> residual `[0:a] - instrumental (- sfx)` via `volume=-1` + `amix normalize=0` (works for `fast_2stem` too) -> skipped.
- `deepClean` config flag (effective with `cinematic_3stem` and a reachable sidecar).

### 2.3 Per-video aspect ratio & per-video Hardsub removal toggle
- `DubTask.render_overrides` JSON (cloud: Alembic `0026_dub_tasks_render_overrides`; local SQLite: DDL + `_LOCAL_ADDED_COLUMNS`). Keys: `aspectPreset`, `aspectFit`, `maskMode`.
- New `aspectFit` (`pad` | `crop` | `blur_bg`).
- Endpoints `GET|PUT|DELETE /api/v1/render/tasks/{taskId}/overrides`; preview accepts unsaved `taskOverrides`; `RenderJobSummary` adds `taskOverrides` + `effectiveSubtitleConfig`; `DubTaskResponse.renderOverrides`.
- Priority: per-video override > job/batch `subtitleConfig` > defaults, read when the worker starts the render; applied identically to full render and quick preview.

### 2.4 Phase 2 Frontend (`src/client/`)
- `types/render.ts`, `types/transvoice.ts`, `services/renderApi.ts`: extended `SubtitleMaskMode` (`"inpaint"`), `RenderSubtitleConfig` (`inpaintFallback`, `aspectFit`, `originalDialogueGainDb`, `deepClean`), `RenderCapabilitiesResponse` (`inpaint*`, `supportsGpuInpaint`, `sep3DeepClean`, `sep3DialogueStem`), `RenderJobSummary` (`taskOverrides`, `effectiveSubtitleConfig`), `DubTask.renderOverrides`, `getTaskRenderOverrides` / `updateTaskRenderOverrides` / `deleteTaskRenderOverrides`, and `fetchQuickRenderPreview` returning `X-Render-*` metadata headers.
- `renderConfigStorage.ts`, `RenderConfigPanel.tsx`, `SettingsWorkspace.tsx` & `RenderQueueTable.tsx`: moved the 3-group studio render configuration (**Âm thanh**, **Video**, **Xóa chữ gốc & Hiện phụ đề dịch**) into Settings (`"render"` accordion section with quick-return button to Step 4); replaced the Render tab toolbar with a 1-line summary bar + quick-jump button (**Cấu hình xuất video**) that auto-opens Settings `"render"`; kept per-video **Xóa hardsub** checkbox + aspect (`Theo chung (...)`) / fit overrides inside `PipelineStepsCell` (`extraControls`) and hid 0-count header badges.
- `VideoListShared.tsx`: `getUnifiedRenderStatusBadge` surfaces `stage === "inpainting"` as `Xóa phụ đề AI <pct>%`.
- `QuickRenderPreviewModal.tsx`: forwards per-video `taskOverrides` and renders `X-Render-Aspect`, `X-Render-Dialogue-Source`, and `X-Render-Mask-Status` (including `fallback:not_cached` notice).

### Refactor / behaviour change
- Full render and quick preview now share `build_video_filter()` / `build_audio_filter()` (previously duplicated).
- **Behaviour change:** the blur/box hardsub mask is computed on the source frame before the aspect transform (it used to land on the output frame, i.e. on the black bars for 9:16/3:4). No change for `aspectPreset = "original"`.
- Quick preview response headers `X-Render-Mask-Mode`, `X-Render-Mask-Status`, `X-Render-Dialogue-Source`, `X-Render-Aspect` (added to CORS `expose_headers`).

## 2. Verification
- `backend/tests/test_phase2_render_quality.py`: 22 passed. Real FFmpeg runs for every `aspectFit` x `maskMode` (output 1080x1920), residual dialogue recovery (440 Hz dialogue kept, 1000 Hz music cancelled > 50x), inpaint sidecar OpenCV engine end to end (white hardsub band removed, size + audio kept), engine/VRAM selection, inpaint plan fallbacks, deep clean cache semantics, speech gate, overrides endpoints.
- Existing render tests (`test_video_render.py`, `test_phase3_render_and_sep3.py`) pass unchanged.
- Full backend suite: 40 failed / 286 passed; failing set identical to the pre-existing baseline.
- ProPainter / STTN / DeepFilterNet / PANNs were not run (not installed on this machine); their integration follows the documented CLIs/APIs and is guarded by fallbacks.

- Live check after migration (local SQLite mode, real task): overrides GET/PUT/DELETE round-trip, `RenderJobSummary.effectiveSubtitleConfig` reflects the override, quick preview PNG + MP4 return 200 with `X-Render-Aspect: 9:16;blur_bg`, `X-Render-Mask-Status: fallback:not_cached` (no inpaint sidecar), `X-Render-Dialogue-Source: residual` (MP4), output 1080x1920 with audio.

## 3. Open Points
- Apply Alembic `0026_dub_tasks_render_overrides` to every other Postgres environment before deploying (shared Supabase DB already done).
- ProPainter CLI defaults (`--save_fps`, `--subvideo_length 50`, `--fp16`) should be validated on the target GPU; override with `INPAINT_PROPAINTER_CMD` if the repo version differs.
- Residual original dialogue is an approximation (AAC stems may leave faint music); the sidecar dialogue stem is preferred when available.
