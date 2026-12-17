# Render mask follows the OCR subtitle band: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the blur/box/inpaint mask that hides the original hardsub is placed over the subtitle band the OCR step used (the band the user drew, or the band auto-detected), instead of the fixed 14% high / 6% from the bottom strip.

**Architecture:** the OCR step already finds the band. A user-drawn band is stored in `dub_tasks.ocr_config.bands`; an auto-detected band is today thrown away, so the OCR stage now saves it under a new key `detectedBand` in the same JSON column. Render computes one effective config from (job config, per-video overrides, subtitle band); the band replaces `marginBottomPct` / `maskHeightPct`, so the mask, the inpaint rectangle and the new subtitle position all follow it without further changes.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, pytest, FFmpeg.

**Spec:** user decision on 2026-12-17 ("chính quy"): render uses the OCR region of each video plus a margin; the auto-detected region is saved so render can use it; videos without a region keep 14% / 6%.

## Global Constraints

- No emoji anywhere. Code, comments and commit messages in English; user-visible text in Vietnamese.
- Layers: `main > api, worker > modules > shared > schemas > models > core`. `modules.render` may import `modules.ocr` (sibling modules, already done by `pipeline`).
- No new DB column and no Alembic migration: `detectedBand` lives in the existing `dub_tasks.ocr_config` JSON column.
- Do not touch `data/`, `models/`, `voices/`. The real-frame check in Task 4 only reads `data/TT122421` and writes to the scratchpad.
- Tests patch the module that calls the function, not a re-export.
- Tests in scope: `backend/tests/modules/render`, `backend/tests/modules/ocr`, `backend/tests/shared/test_gpu_sharing.py`, `backend/tests/integration/test_translation_chain_glossary_and_disk_cleaner.py` (calls `apply_task_render_overrides`), `backend/tests/integration/test_ocr_tuning_climax_and_speaker_knn.py` (calls `extract_hardsub_srt_detailed`), `lint-imports`. Full suite only on a merge order.

## Decisions

| Question | Decision |
| --- | --- |
| Which band when the user drew 2-3 bands | The lowest one (largest `y + h`). A union would blur most of the frame when one band is at the top. |
| Margin around the band | `MASK_PAD_PCT = 1.0` above and below. Detected bands already carry 5% padding from detection. |
| Band taller than the 35% mask limit | Keep the bottom edge, cut from the top. |
| Horizontal extent | Mask stays full width (as today). |
| Render settings sliders (`maskHeightPct`, `marginBottomPct`) | Used only when the video has no band. No UI change in this plan. |
| When the detected band is saved | Only when OCR output is accepted (not rejected and not fallen back to ASR). A rejected run often means the band was wrong. |
| User saves an OCR region later | `_stored()` normalizes and drops `detectedBand`; the user band wins. Next OCR run without a user band detects again. |

## Review Focus

1. Video processed before this change (no `detectedBand`, no user band): render must be byte-identical to today (14% / 6%). Pinned in Task 2.
2. User band at the very top of the frame (y = 2): the existing 40% limit on `marginBottomPct` means the mask cannot reach it; render falls back to the settings (changed after the final review: clamping blurred mid-frame). Known limit, recorded in STATUS. Pinned in Task 2.
3. `ocr_config` JSON written by the worker must not change `isDefault` in the OCR config API, or the UI would show the video as "Đã khoanh OCR". Pinned in Task 1.
4. Preview (`/preview`) and full render must give the same mask for the same video. Pinned in Task 3.
5. Detected band on a video where OCR fell back to ASR must not be saved. Pinned in Task 1.

---

### Task 1: Save the auto-detected band (OCR side)

**Files:**
- Modify: `backend/app/modules/ocr/ocr_quality.py`
- Modify: `backend/app/modules/ocr/ocr_hardsub.py`
- Modify: `backend/app/worker/stages/ocr_stage.py`
- Test: `backend/tests/modules/ocr/test_ocr_roi_and_fallback.py`

**Interfaces:**
- Produces in `ocr_quality`:
  - `DETECTED_BAND_KEY = "detectedBand"`
  - `with_detected_band(raw: Any, band: Band) -> dict[str, Any]`: `normalize_ocr_config(raw)` plus `{"detectedBand": band.to_dict()}`.
  - `mask_band(raw: Any) -> Band | None`: lowest user band from `normalize_ocr_config(raw)["bands"]`; otherwise `normalize_band(raw["detectedBand"])` when `raw` is a dict; otherwise `None`.
- Produces in `ocr_hardsub.extract_hardsub_srt_detailed`: new keyword `on_band_detected: Callable[[ocr_quality.Band], None] | None = None`, called once with the detected band when detection returns one.
- Produces in `ocr_stage`: `HardsubOcrState.detected_band: ocr_quality.Band | None = None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_mask_band_prefers_lowest_user_band_then_detected():
    two = {"bands": [{"x": 0, "y": 5, "w": 100, "h": 10}, {"x": 0, "y": 70, "w": 100, "h": 12}]}
    assert ocr_quality.mask_band(two) == ocr_quality.Band(0.0, 70.0, 100.0, 12.0)
    detected = ocr_quality.with_detected_band(None, ocr_quality.Band(0.0, 72.0, 100.0, 16.0))
    assert ocr_quality.mask_band(detected) == ocr_quality.Band(0.0, 72.0, 100.0, 16.0)
    both = {**two, "detectedBand": {"x": 0, "y": 40, "w": 100, "h": 10}}
    assert ocr_quality.mask_band(both).y == 70.0
    assert ocr_quality.mask_band(None) is None

def test_detected_band_does_not_mark_config_as_user_chosen():
    stored = ocr_quality.with_detected_band(None, ocr_quality.Band(0.0, 72.0, 100.0, 16.0))
    assert ocr_quality.normalize_ocr_config(stored) == ocr_quality.DEFAULT_OCR_CONFIG
    assert ocr_quality.tuning_from_config(stored).bands == ()
```

Extend `test_detected_band_is_used_only_without_a_chosen_region`: pass `on_band_detected=seen_bands.append` through `_capture_bands` and assert it receives `[detected]` for the auto case and `[]` for `detected=None` and for the chosen-region case.

Add `test_detected_band_saved_only_when_ocr_is_accepted` next to `test_sparse_ocr_falls_back_to_asr`, reusing its setup: with 60 cues `values` passed to `_fenced_update_task` contain `ocr_config` whose `detectedBand` equals the detected band; with 2 cues (fallback) no call carries `ocr_config`.

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/ocr -q`
Expected: FAIL (`mask_band` / `with_detected_band` / `on_band_detected` not defined).

- [ ] **Step 3: Implement**

- `ocr_quality`: the three names above. `normalize_ocr_config` stays unchanged (it already drops unknown keys).
- `ocr_hardsub.extract_hardsub_srt_detailed`: after `detected = ...`, call `on_band_detected(detected)` when both are not `None`.
- `ocr_stage.run_hardsub_ocr_pass`: pass `on_band_detected=` a function that sets `ocr_state.detected_band`.
- `ocr_stage`: new `async def _save_detected_band(*, db, task, worker_id, attempts, lost_lease_event, ocr_state) -> None`; when `ocr_state.detected_band` is set and `ocr_quality.tuning_from_config(task.ocr_config).bands` is empty, call `_fenced_update_task(..., values={"ocr_config": ocr_quality.with_detected_band(task.ocr_config, band)}, emit_sse=False)` and set `task.ocr_config` to the same value. Call it in `run_primary_hardsub_ocr` inside the accepted branch and in `merge_hybrid_ocr` inside the merged branch.

- [ ] **Step 4: Run the tests**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/ocr backend/tests/shared/test_gpu_sharing.py backend/tests/integration/test_ocr_tuning_climax_and_speaker_knn.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/ocr backend/app/worker/stages/ocr_stage.py backend/tests/modules/ocr
git commit -m "feat(ocr): keep the auto-detected subtitle band on the task"
```

### Task 2: Turn a band into mask geometry (render config)

**Files:**
- Modify: `backend/app/modules/render/render_config.py`
- Test: `backend/tests/modules/render/test_render_quality.py`

**Interfaces:**
- Consumes: `ocr_quality.Band`, `ocr_quality.mask_band` (Task 1).
- Produces in `render_config`:
  - `MASK_PAD_PCT = 1.0`
  - `apply_subtitle_band(cfg: dict[str, object], band: Band | None) -> dict[str, object]`: returns `cfg` unchanged for `None`; otherwise `top = band.y - MASK_PAD_PCT`, `bottom = band.y + band.h + MASK_PAD_PCT` (both clamped to 0-100), `maskHeightPct = min(35, bottom - top)` (at least 4), `marginBottomPct = 100 - bottom`, then `normalize_subtitle_config`.
  - `resolve_render_config(subtitle_config: dict | None, overrides: dict | None, ocr_config: Any) -> dict[str, object]`: `apply_subtitle_band(apply_task_render_overrides(subtitle_config, overrides), ocr_quality.mask_band(ocr_config))`.

- [ ] **Step 1: Write the failing tests**

```python
def test_subtitle_band_sets_mask_geometry():
    base = render_config.normalize_subtitle_config(None)
    band = ocr_quality.Band(0.0, 77.0, 100.0, 10.0)
    cfg = render_config.apply_subtitle_band(base, band)
    assert (cfg["marginBottomPct"], cfg["maskHeightPct"]) == (12.0, 12.0)

def test_no_band_keeps_legacy_mask():
    base = render_config.normalize_subtitle_config({"maskHeightPct": 20, "marginBottomPct": 3})
    assert render_config.resolve_render_config(base, None, None) == base

def test_tall_band_keeps_bottom_edge_and_top_band_clamps():
    tall = render_config.apply_subtitle_band(render_config.normalize_subtitle_config(None), ocr_quality.Band(0.0, 40.0, 100.0, 50.0))
    assert (tall["marginBottomPct"], tall["maskHeightPct"]) == (9.0, 35.0)
    top = render_config.apply_subtitle_band(render_config.normalize_subtitle_config(None), ocr_quality.Band(0.0, 2.0, 100.0, 8.0))
    assert top["marginBottomPct"] == 40.0
```

Add `test_mask_filter_covers_detected_band`: with `resolve_render_config(None, None, {"detectedBand": {"x": 0, "y": 77, "w": 100, "h": 10}})`, `render_filters._mask_geometry(1920, 1080, cfg)` covers rows 820-950 of a 1080-high frame (`mask_y <= 820` and `mask_y + mask_h >= 950`).

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render/test_render_quality.py -q`
Expected: FAIL (`apply_subtitle_band` not defined).

- [ ] **Step 3: Implement the two functions and the constant in `render_config.py`**

- [ ] **Step 4: Run the tests**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/render/render_config.py backend/tests/modules/render/test_render_quality.py
git commit -m "feat(render): derive the hardsub mask from the subtitle band"
```

### Task 3: Use it in full render, preview and job summaries

**Files:**
- Modify: `backend/app/modules/render/video_renderer.py` (line ~132, and export `resolve_render_config`)
- Modify: `backend/app/modules/render/router.py` (`_to_summary` ~line 133, `preview_render_segment` ~line 404)
- Test: `backend/tests/modules/render/test_render_quality.py`

**Interfaces:**
- Consumes: `render_config.resolve_render_config` (Task 2).

- [ ] **Step 1: Write the failing test**

`test_preview_and_render_use_the_same_band`: build a fake task `SimpleNamespace(render_overrides=None, ocr_config={"detectedBand": {...y 77, h 10}})`; patch `video_renderer.render_quick_preview` in `router` to capture `subtitle_config`; call the preview endpoint the same way `test_task_overrides_endpoints_roundtrip` does; assert the captured `marginBottomPct` and `maskHeightPct` equal `resolve_render_config(None, None, task.ocr_config)`. If the endpoint setup is too heavy, assert the same on `router._to_summary(job, task).effective_subtitle_config`.

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render/test_render_quality.py -q -k same_band`
Expected: FAIL (14 / 6 instead of the band values).

- [ ] **Step 3: Replace the three `apply_task_render_overrides(...)` calls with `resolve_render_config(<config>, <overrides>, getattr(task, "ocr_config", None))`**

- [ ] **Step 4: Run the tests in scope**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render backend/tests/modules/ocr backend/tests/shared/test_gpu_sharing.py backend/tests/integration/test_translation_chain_glossary_and_disk_cleaner.py backend/tests/integration/test_ocr_tuning_climax_and_speaker_knn.py -q` and `.venv/Scripts/lint-imports`
Expected: PASS, contract kept.

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/render backend/tests/modules/render
git commit -m "feat(render): apply the subtitle band in render, preview and summaries"
```

### Task 4: Real-frame check and documents

**Files:**
- Modify: `CHANGELOG.md`, `docs/STATUS.md`, `docs/decisions.md`, `docs/nozvi-pipeline.md` (render step: where the mask comes from)

- [ ] **Step 1: Real frame.** From `data/TT122421` (read only), grab one frame with Chinese subtitles, run FFmpeg with `build_video_filter(resolve_render_config(None, None, {"detectedBand": <band from detect_subtitle_band_sync on that video>}), ...)` and write a PNG to the scratchpad. Expected: no part of the original subtitle is readable. Write the same frame with the legacy 14 / 6 for comparison.
- [ ] **Step 2: Documents.** CHANGELOG entry for `fix/mask-follows-ocr-band`; STATUS: record the behaviour and that the render sliders now apply only without a band; decisions: why a JSON key instead of a column (no migration on the shared Supabase); pipeline: mask source order (user band, detected band, settings).
- [ ] **Step 3: `GN detect-changes --scope all`**, compare with this plan's file list.
- [ ] **Step 4: Commit**

```bash
git add CHANGELOG.md docs
git commit -m "docs: record mask placement from the OCR subtitle band"
```
