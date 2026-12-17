# Branch KB Delta — `feat/phase3-backend`

- **Branch:** `feat/phase3-backend`
- **Parent Branch:** `feat/phase2-backend` (inherits the Phase 0/1/2 deltas; all phases are still uncommitted in the same working tree)
- **Date:** 2026-12-14
- **Status:** Implemented & verified locally (BE + FE Phase 3 complete; unmerged, uncommitted). Alembic `0027` & `0028` NOT yet applied to the shared Supabase DB.
- **Scope:** Roadmap Phase 3 full stack (3.1, 3.2, 3.3 BE + FE) + removal of LLM SRT proofread & Microsoft Edge TTS.
- **API contract:** `docs/api/phase3-ocr-voice-contract.md`

---

## 1. Summary of Changes

### 3.1 Chinese hardsub OCR + `srt_score`
- New `services/ocr_quality.py`: per-task OCR config (`bands` = up to 3 ROI rectangles in percent + `boxguard` / `edgetrim` / `zhBigram` / `recheck` / `fps` / `minConfidence` / `diffThreshold`), box guards, edge trimming, Chinese plausibility (`zh_language_score`: GB2312/Big5 character commonness, jieba word coverage when installed, in-episode bigram support), cue / episode scoring, score file persistence.
- `ocr_hardsub`: multi-band extraction (one FFmpeg pass over the union of bands, per-band diff gate, per-band static-text guard when 2+ bands), `filter_ocr_boxes_detailed` (confidence), `merge_ocr_observations_detailed` (per-cue evidence; `zh_check` consensus), `score_ocr_cues`, low-score recheck from full-resolution upscaled frames, `extract_hardsub_srt_detailed`, `grab_frame_png/bgr`, `ocr_frame_bands`. Legacy `extract_hardsub_srt_cues` / `filter_ocr_boxes` / `merge_ocr_observations_to_cues` keep their behaviour.
- SRT stage: OCR uses `task.ocr_config` (new tuning switches on by default); after the final SRT every cue is scored (OCR evidence, or Whisper `avg_logprob` / `no_speech_prob` + Chinese check) into `data/<video>/<video>.score.json`; summary in `dub_tasks.srt_quality`.
- Endpoints (`endpoints/transvoice_ocr.py`): `GET|PUT|DELETE /transvoice/tasks/{id}/ocr-config`, `PUT /transvoice/batches/{id}/ocr-config`, `GET /transvoice/tasks/{id}/frame`, `POST /transvoice/tasks/{id}/ocr/preview`, `POST /transvoice/tasks/{id}/ocr/rerun`, `GET /transvoice/tasks/{id}/srt-score`. `DubTaskResponse` adds `ocrConfig`, `srtQuality`. Frame headers added to CORS `expose_headers`.

### 3.2 `climax_voice` + KNN clustering / voice borrowing
- New `services/climax_voice.py`: per-cue `climaxScore` (loudness z-score, pitch vs. same-role median, exclamation marks), market config normalization, PCM gain with soft limiter.
- `markets.tts_climax_config` (JSON): `enabled`, `threshold`, `gainDb`, `geminiStyle`, `refAudio/refText{male,female}`; `PATCH /markets/{id}` merges `ttsClimaxConfig`; voice-sample endpoints accept `?variant=climax` (`<gender>_climax.wav` slots).
- `narration`: climax lines use role key `<role>_climax` (OmniVoice: climax reference sample or the normal one + `gainDb`; separate cue cache), Gemini style prompt (`synthesize_gemini_tts_pcm(style=)`). `Line.climax` manual override (`climaxManual`). Draft carries `characters`, `genderEngine`, `climax`.
- `tts_qc.relax_for_climax`: shrill / pitch_mismatch on climax lines -> `recovered` (with `climaxRelaxed`).
- New `services/speaker_identity.py`: CAM++ (sherpa-onnx) character centroids, near-duplicate character clustering, KNN role borrowing for rare / undecided characters, cue-level KNN for still-unassigned rows (`roleSource: "knn"`).

### 3.3 Male/Female detection (ECAPA-TDNN gender classifier, replaces SpeechBrain)
- Decision (user, 2026-12-14): SpeechBrain has no official gender model (its ECAPA checkpoint only gives speaker embeddings), so 3.3 uses `JaesungHuh/voice-gender-classifier` (ECAPA-TDNN, MIT, VoxCeleb2, 98.7% reported). Network vendored unmodified in `worker/ecapa_gender.py` with its MIT notice (file-path helpers removed).
- `worker/gender_id.py`: child process, up to 6 longest spans per character, duration-weighted softmax -> `probMale`; GPU when available; weights cached in `MEDIA_DATA_DIR/.models/gender`. It removes its own folder from `sys.path` first (`worker/queue.py` shadows stdlib `queue`, which torch imports).
- Interpreter discovery: `GENDER_PYTHON` > backend interpreter > `DIARIZATION_PYTHON` > `.venv/diarization` (needs torch, torchaudio, huggingface_hub, safetensors).
- Decision order: manual > model probability (overrides F0 only when confidence >= 0.6) > F0; then KNN borrowing on CAM++ embeddings (the gender network's features separate genders, not people, so they are not used for clustering). Fallback to F0 when the model is missing or fails.
- `speaker_review.analyze`: keeps `character` on rows, runs identity + row KNN + climax annotation, stores `characters`, `genderEngine`, `identityVersion`; re-analysis marker `reanalyze.flag`. Analyses without `identityVersion` are recomputed on next prepare.
- Endpoints (`endpoints/speakers.py`): `GET /tts/speakers/{taskId}`, `POST /tts/speakers/{taskId}/reanalyze`.

### Cleanup: Removed LLM SRT Proofreader & Microsoft Edge TTS
- Extracted shared SRT utilities (`SrtCue`, `_ts_to_ms`, `_ms_to_ts`, `parse_srt_cues`, `render_srt_cues`) into `backend/app/services/srt_utils.py`, deleted `backend/app/services/srt_proofreader.py` & `backend/tests/test_srt_proofreader.py`, removed `SRT_PROOFREAD_*` settings and proofread stage in `srt_stage.py`, renamed `ocr_quality.py` diff flag from `proofread` to `edited`.
- Removed `edge-tts` dependency, `EDGE_TTS_*` config, `synthesize_edge_tts_pcm`/`check_edge_tts_health` (`tts_engines.py`), Edge synthesis branch & semaphore/cooldown (`narration.py`), Edge climax prosody (`climax_voice.py`), and FE Edge TTS UI/presets (`translationPrompt.ts`, `MarketsWorkspace.tsx`, `TransVoiceWorkspace.tsx`, `TtsQueueTable.tsx`).
- Default TTS provider changed from `edge_tts` to `omnivoice` (Alembic `0028_remove_edge_tts_default` + runtime fallback normalization for legacy `edge_tts` DB rows).
- Updated `docs/nozvi-pipeline.md` to reflect the clean 4-step pipeline.

### 3.4 Frontend Phase 3 (3.1, 3.2, 3.3)
- **Types & API clients (`src/client/types/transvoice.ts`, `src/client/services/transVoiceApi.ts`, `src/client/types/market.ts`, `src/client/services/marketApi.ts`):** Added Phase 3 OCR ROI, frame snapshot, OCR preview/rerun, `srt_score`, `ttsClimaxConfig`, `?variant=climax` voice sample endpoints, and ECAPA-TDNN speaker identity / reanalyze API functions.
- **3.1 OCR ROI Editor & SRT Quality (`OcrRoiEditorPanel.tsx`, `SrtCompareModal.tsx`, `BatchQueueTable.tsx`, `TransVoiceWorkspace.tsx`):**
  - New `OcrRoiEditorPanel.tsx`: interactive multi-band ROI canvas (drag-to-draw up to 3 bands on task frame snapshot with timeline scrubber, OCR preview boxes overlay, tuning switches `boxguard`/`edgetrim`/`zhBigram`/`recheck`, Save / Apply Batch / Reset / Rerun OCR).
  - `SrtCompareModal.tsx`: added `"Chọn vùng OCR"` panel toggle, `GET /srt-score` loader, summary `Điểm SRT` badge, `"Độ tin cậy thấp"` cue filter, and per-cue confidence & Vietnamese flag badges.
  - `BatchQueueTable.tsx`: displays episode `srtQuality` badge (`SRT <score> · <lowCount> thấp`).
- **3.2 Climax Voice UI (`VoiceSampleEditor.tsx`, `MarketsWorkspace.tsx`, `NarrationPanel.tsx`):**
  - `VoiceSampleEditor.tsx`: supports `variant="climax"` routed to `?variant=climax` and `ttsClimaxConfig.refText`.
  - `MarketsWorkspace.tsx`: added **Giọng cao trào** section in Edit Market modal (`enabled`, `threshold`, `gainDb`, `geminiStyle` for Gemini, and `<VoiceSampleEditor variant="climax" />` for OmniVoice; no Edge TTS controls).
  - `NarrationPanel.tsx`: per-line 3-state climax selector (`auto` / `on` / `off`), `climaxScore` pill, `"Cao trào"` filter tab, `qc.climaxRelaxed` Vietnamese explanation, and `PUT /tts/{taskId}/{marketId}` serialization of `climax: l.climaxManual ? Boolean(l.climax) : null`.
- **3.3 ECAPA-TDNN Speaker Identity & Gender UI (`NarrationPanel.tsx`):**
  - Fetches `GET /api/v1/tts/speakers/{taskId}` to render the **Nhân vật & Giới tính** summary bar (engine badge `ECAPA-TDNN` / `Phân tích cao độ F0`, stale-analysis badge, `knnResolvedCount`, `climaxCandidateCount`), expandable character table (`NV #id`, gender, `genderConfidence`, `probMale`, `genderMethod`, `cluster`/`borrowedFrom`, line count), per-line `NV #id` & `KNN` badges, and `"Phân tích lại người nói"` button with inline confirmation calling `POST /api/v1/tts/speakers/{taskId}/reanalyze`.

### Infra
- Alembic `0027_ocr_srt_score_climax` (3 nullable JSONB columns); local SQLite DDL + `_LOCAL_ADDED_COLUMNS` for the two `dub_tasks` columns.
- `requirements-gender.txt`, `bootstrap.ps1 -Extras gender`, `jieba` in `requirements-ocr.txt`, `.env.example` (`HARDSUB_OCR_RECHECK_LIMIT`, `GENDER_*`).

## 2. Verification
- `backend/tests/test_phase3_backend.py`: 27 passed (config normalization, band layout, boxguard / edgetrim, zh scoring, variant choice, merge evidence + scores, SRT scoring + persistence, real RapidOCR multi-band run where the legacy band misses the top subtitle, per-band static guard, climax detection on synthesized speech, climax config / QC relax / voice slots / manual flag, gender decisions, clustering + KNN borrowing, row KNN, identify with and without the gender model, OCR + speaker endpoints).
- Real video check (local data, 40 s clip): ROI preview at y=64-80% read `这大学同学会` (conf 0.9997); full OCR produced 22 correct cues (episode score 95) where the existing ASR SRT had misheard words (`这大学统训会`). Default bottom band found nothing (subtitles sit at ~71% height), which is the case the ROI tool targets. Climax scoring and CAM++ row embeddings ran on the same clip.
- Full backend suite: 41 failed / 313 passed; 40 are the pre-existing baseline. The other one was `test_phase2_render_quality::test_task_overrides_endpoints_roundtrip`, broken by an outside change that added `maskMode` to the render overrides; the assertion was updated (`exclude_none`).
- Gender model run for real (CUDA, local data, 40 s clip, 14 lines with an F0 verdict): agreed on 11/14; the 3 disagreements were high-pitched male voices that F0 called female (verified on frames: young men speaking), the model was right; it also decided 2 lines F0 left open. First run incl. ~60 MB download ~30 s.
- Frontend build & tests (Phase 3 FE): `npm run build` (`tsc --noEmit && vite build`) passed with 0 errors; `npm test` passed 56/56 (including `uiCopyGuardrail.test.js` and `phase3SecurityAudit.test.js`).

## 3. Open Points
- Apply Alembic `0027_ocr_srt_score_climax` to every Postgres environment before deploying.
- The gender model is trained on VoxCeleb (interview speech); dubbed drama audio with music may score lower; F0 + manual choice remain as safety nets.
- Offline machines: pre-download the weights and set `GENDER_MODEL` to the local folder.
- Climax samples for OmniVoice must be uploaded per market (`?variant=climax`); without them climax lines use the normal sample + gain.
- Speaker analyses made before this branch are recomputed (diarization re-run) on the next prepare.
