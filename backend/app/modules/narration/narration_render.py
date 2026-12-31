"""Narration audio rendering: per-cue TTS synthesis, slot fitting and final mixdown."""

import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
import logging
from pathlib import Path
import shutil
import time
from tempfile import TemporaryDirectory
from typing import Awaitable, Callable

import httpx
import numpy as np

from backend.app.core.config import settings
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.modules.narration.narration_cache import (
    _clear_qc_report,
    _cue_cache_key,
    _read_cached_pcm,
    _read_cached_qc,
    _write_cached_pcm,
    _write_cached_qc,
    _write_qc_report,
    clear_cue_cache_keep_qc_report,
    cue_cache_dir,
)
from backend.app.modules.narration.narration_draft import (
    _has_speakable_text,
    speakable_text,
    auto_split_long_lines,
    export_path,
    missing_voice_error,
    output_path,
)
from backend.app.modules.narration.narration_errors import LineTooLong, ReviewError
from backend.app.modules.narration.narration_grouping import group_cue_entries
from backend.app.modules.narration import narration_vina
from backend.app.modules.speakers import climax_voice
from backend.app.modules.speakers import speaker_review as speakers
from backend.app.modules.translation.srt_translator import condense_single_cue_text
from backend.app.modules.tts import tts_common
from backend.app.modules.tts import tts_gemini
from backend.app.modules.tts import tts_omnivoice
from backend.app.modules.tts import tts_qc
from backend.app.modules.tts import tts_vina
from backend.app.modules.tts import tts_voice_samples
from backend.app.shared import hardware_policy
from backend.app.shared import resource_lanes

logger = logging.getLogger(__name__)


SLOT_MAX_SPILLOVER_MS = 1200
NARRATION_MP3_BITRATE = "128k"
# Lines are trimmed close to the voice; without these fades each cut is heard as a tick.
LINE_FADE_IN_SAMPLES = 24 * 5
LINE_FADE_OUT_SAMPLES = 24 * 20


def _fade_line_edges(samples: bytes) -> bytes:
    pcm = np.frombuffer(samples, dtype="<i2").astype(np.float32)
    fade_in = min(LINE_FADE_IN_SAMPLES, pcm.size // 2)
    fade_out = min(LINE_FADE_OUT_SAMPLES, pcm.size // 2)
    if fade_in:
        pcm[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)
        pcm[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)
    return pcm.astype("<i2").tobytes()


def _mix_into_track(audio, offset: int, samples: bytes) -> None:
    samples = _fade_line_edges(samples)
    audio.seek(offset)
    existing = audio.read(len(samples))
    if existing:
        new_arr = np.frombuffer(samples, dtype="<i2").astype(np.int32, copy=True)
        old_arr = np.frombuffer(existing, dtype="<i2")
        overlap = min(new_arr.size, old_arr.size)
        if overlap > 0:
            new_arr[:overlap] += old_arr[:overlap]
            np.clip(new_arr[:overlap], -32768, 32767, out=new_arr[:overlap])
        samples = new_arr.astype("<i2").tobytes()
    audio.seek(offset)
    audio.write(samples)


async def render(
    task,
    market,
    draft,
    *,
    omnivoice_api_url: str = "",
    omnivoice_api_key: str = "",
    gemini_api_key: str = "",
    gemini_tts_model: str = "",
    on_progress: Callable[[int, int, str], Awaitable[None]] | None = None,
    usage_collector: dict[str, int] | None = None,
):
    raw_provider = (draft.get("provider") or "omnivoice").strip().lower()
    provider = "omnivoice" if raw_provider in ("", "edge_tts") else raw_provider
    dest = output_path(task, market)
    dest.parent.mkdir(parents=True, exist_ok=True)
    cache_root = cue_cache_dir(task, market)
    raw_lines = draft["lines"]
    lines = auto_split_long_lines(
        raw_lines,
        chars_per_second=float(getattr(market, "chars_per_second", 15.0) or 15.0),
    )
    spoken_indices = [i for i, l in enumerate(lines) if _has_speakable_text(l.get("text"))]
    total_spoken = len(spoken_indices)
    completed = 0
    if on_progress is not None:
        await on_progress(0, total_spoken, "synthesizing")

    qc_records: list[dict] = []
    if provider != "omnivoice":
        _clear_qc_report(task, market)

    climax_cfg = draft.get("climax") or {}

    def _flag_no_audio(entry: dict) -> None:
        # The engine returned nothing even after its own retries: keep this cue silent and
        # flag it for review instead of failing the whole video.
        logger.warning(
            "event=tts_cue_no_audio task_id=%s market=%s cue=%s text=%r",
            getattr(task, "id", ""),
            getattr(market, "code", ""),
            entry.get("cue_index"),
            str(entry.get("text") or "")[:80],
        )
        _collect_qc(entry, tts_qc.summarize_qc_outcome(tts_qc.QcReport(ok=False, reason="empty")))

    def _collect_qc(entry: dict, record: dict | None) -> None:
        if record and str(entry.get("role", "")).endswith(climax_voice.CLIMAX_SUFFIX):
            record = tts_qc.relax_for_climax(record)
        if record:
            # A merged sentence covers several review lines: flag each of them.
            for line in entry.get("lines") or [entry["line"]]:
                qc_records.append({
                    **record,
                    "start": int(line["start"]),
                    "end": int(line["end"]),
                })

    with TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp)
        pcm, output = root / "audio.raw", root / "result.mp3"
        if provider == "omnivoice":
            from backend.app.modules.tts import voice_catalog

            ref_audio_cfg = draft.get("refAudio") or {}
            ref_text_cfg = draft.get("refText") or {}
            ref_seed_cfg = draft.get("refSeed") or {}
            rate = float(draft.get("rate") or 1.0)
            resolved_refs: dict[str, Path] = {}
            for role in ("male", "female", "male" + climax_voice.CLIMAX_SUFFIX, "female" + climax_voice.CLIMAX_SUFFIX):
                rel = ref_audio_cfg.get(role) or ""
                if rel:
                    found = tts_voice_samples.resolve_voice_sample_file(rel)
                    if found is not None:
                        resolved_refs[role] = found
                    elif climax_voice.base_role(role) == role:
                        # The file was there when the job was queued. Without it the server
                        # would read every line in a random voice.
                        raise missing_voice_error(role, market.code)
            effective_url = (omnivoice_api_url or "").strip() or settings.OMNIVOICE_API_URL
            effective_key = (omnivoice_api_key or "").strip() or settings.OMNIVOICE_API_KEY
            omnivoice_lane = (
                resource_lanes.lanes.gpu_compute
                if resource_lanes.is_local_omnivoice_url(effective_url)
                else resource_lanes.lanes.network
            )
            lane_order = omnivoice_lane.ticket()

            lane_wait_s = 0.0

            @asynccontextmanager
            async def _tts_slot():
                nonlocal lane_wait_s
                queued = time.monotonic()
                async with omnivoice_lane.hold(
                    priority=resource_lanes.PRIORITY_TTS,
                    order=lane_order,
                    label=f"tts:{task.id}",
                ):
                    lane_wait_s += time.monotonic() - queued
                    yield

            in_flight: deque[tuple[asyncio.Task[list[bytes]], list[dict], dict[int, dict]]] = deque()
            client = httpx.AsyncClient() if effective_url else None
            try:
                voice_ids: dict[str, str] = {}
                if client is not None and effective_url:
                    for role, ref_path in resolved_refs.items():
                        # Without a voice_id the server would read every cue in a random
                        # voice (and the cue cache would keep it), so a failed registration
                        # stops the render.
                        try:
                            voice_ids[role] = await tts_omnivoice.register_omnivoice_voice(
                                client=client,
                                api_url=effective_url,
                                api_key=effective_key,
                                ref_audio_path=ref_path,
                                ref_text=(ref_text_cfg.get(role) or "").strip(),
                            )
                        except tts_common.TtsEngineError as err:
                            raise ReviewError(str(err)) from err
                        if not voice_ids[role]:
                            raise ReviewError(
                                "Không nạp được giọng mẫu lên máy chủ OmniVoice. Vui lòng thử lại."
                            )

                # Pre-compute effective slot window for each spoken cue (harmonized with Step 2 slot budget)
                market_max_atempo = tts_qc.resolve_max_natural_atempo(
                    getattr(market, "code", None),
                    getattr(market, "target_language", None),
                )

                async def _condense_for_market(text_to_shorten: str, max_chars: int) -> str | None:
                    return await condense_single_cue_text(
                        text_to_shorten,
                        max_chars=max_chars,
                        target_language=getattr(market, "target_language", None),
                    )

                # Lines of one voice spoken in one breath become one sentence entry, so the
                # fragments share their time and keep one intonation (narration_grouping).
                cue_entries = group_cue_entries(
                    [
                        {
                            "cue_index": idx,
                            "line": lines[idx],
                            "role": climax_voice.role_for_line(
                                draft["voices"][str(lines[idx]["speaker"])], lines[idx], climax_cfg
                            ),
                            "text": speakable_text(lines[idx].get("text")),
                        }
                        for idx in spoken_indices
                    ],
                    spillover_ms=SLOT_MAX_SPILLOVER_MS,
                )

                # Batch size and queued batches follow this machine's hardware mode. In max
                # mode one batch synthesizes, the next waits and one is in quality checks, so
                # this video wins the next GPU slot over later videos; lighter modes keep one
                # batch at a time so the GPU rests between them (hardware_policy).
                hw_limits = hardware_policy.get_active_hardware_limits()
                batch_size = max(1, int(hw_limits.omnivoice_batch_size))
                max_in_flight = (
                    max(1, int(hw_limits.gpu_batches_in_flight))
                    if omnivoice_lane is resource_lanes.lanes.gpu_compute
                    else 1
                )
                with pcm.open("w+b") as audio:
                    async def _store_oldest_batch() -> None:
                        nonlocal completed
                        batch_task, chunk, chunk_qc = in_flight[0]
                        try:
                            clips = await batch_task
                        except tts_common.DurationExceededError:
                            raise LineTooLong(chunk[0]["line"]) from None
                        except tts_common.TtsEngineError as err:
                            raise ReviewError(str(err)) from err
                        finally:
                            if batch_task.done():
                                in_flight.popleft()
                        for entry, samples in zip(chunk, clips):
                            if not samples:
                                _flag_no_audio(entry)
                                continue
                            if entry["role"] != climax_voice.base_role(entry["role"]):
                                samples = climax_voice.apply_gain_pcm(samples, float(climax_cfg.get("gainDb") or 0.0))
                            _write_cached_pcm(cache_root, entry["cache_key"], samples)
                            qc_record = chunk_qc.get(int(entry["cue_index"]))
                            if qc_record:
                                _write_cached_qc(cache_root, entry["cache_key"], qc_record)
                            _collect_qc(entry, qc_record)
                            _mix_into_track(audio, entry["line"]["start"] * 48, samples)
                        completed += sum(len(e["lines"]) for e in chunk)
                        if on_progress is not None:
                            await on_progress(completed, total_spoken, "synthesizing")

                    if client is not None and effective_url and batch_size > 1:
                        # Group by voice role so each GPU batch shares one voice_id / instruct
                        by_role: dict[str, list[dict]] = defaultdict(list)
                        for entry in cue_entries:
                            by_role[entry["role"]].append(entry)
                        for role, role_entries in by_role.items():
                            base = climax_voice.base_role(role)
                            ref_key = role if role in resolved_refs else base
                            ref_path = resolved_refs.get(ref_key)
                            ref_text = (ref_text_cfg.get(ref_key) or "").strip() if ref_path else ""
                            instruct = "male" if base == "male" else "female"
                            vid = voice_ids.get(ref_key, "")
                            ref_hash = (draft.get("refHash") or {}).get(ref_key, "")
                            role_seed = ref_seed_cfg.get(base)
                            if not isinstance(role_seed, int):
                                role_seed = voice_catalog.stable_seed_for_voice(
                                    ref_hash=ref_hash,
                                    role=base,
                                )
                            pending_entries: list[dict] = []
                            completed_before_cache = completed
                            for entry in role_entries:
                                ckey = _cue_cache_key(
                                    provider="omnivoice",
                                    model=settings.OMNIVOICE_MODEL_ID,
                                    voice=role,
                                    rate=f"{rate:.3f}",
                                    text=entry["text"],
                                    max_duration_ms=entry["max_duration_ms"],
                                    ref_hash=ref_hash,
                                )
                                entry["cache_key"] = ckey
                                cached = _read_cached_pcm(cache_root, ckey)
                                if cached is not None:
                                    _mix_into_track(audio, entry["line"]["start"] * 48, cached)
                                    _collect_qc(entry, _read_cached_qc(cache_root, ckey))
                                    completed += len(entry["lines"])
                                else:
                                    pending_entries.append(entry)
                            if completed > completed_before_cache and on_progress is not None:
                                await on_progress(completed, total_spoken, "synthesizing")
                            # A batch runs as long as its longest cue, so group cues of similar
                            # length. Longest first, so the first batch already needs the most VRAM.
                            pending_entries.sort(key=lambda e: len(e["text"]), reverse=True)
                            for start_i in range(0, len(pending_entries), batch_size):
                                chunk = pending_entries[start_i : start_i + batch_size]
                                if len(in_flight) >= max_in_flight:
                                    await _store_oldest_batch()
                                chunk_qc: dict[int, dict] = {}
                                batch_task = asyncio.create_task(
                                    tts_omnivoice.synthesize_omnivoice_batch_pcm(
                                        client=client,
                                        api_url=effective_url,
                                        api_key=effective_key,
                                        items=chunk,
                                        voice_id=vid,
                                        ref_audio_path=ref_path,
                                        ref_text=ref_text,
                                        instruct="" if (vid or ref_path) else instruct,
                                        speed=rate,
                                        temp_dir=root,
                                        seed=role_seed,
                                        expected_role=base,
                                        max_natural_atempo=market_max_atempo,
                                        condense_text_fn=_condense_for_market,
                                        enable_qc=True,
                                        qc_sink=chunk_qc,
                                        gpu_slot=_tts_slot,
                                    )
                                )
                                in_flight.append((batch_task, chunk, chunk_qc))
                        while in_flight:
                            await _store_oldest_batch()
                    else:
                        for entry in cue_entries:
                            role = entry["role"]
                            base = climax_voice.base_role(role)
                            ref_key = role if role in resolved_refs else base
                            ref_path = resolved_refs.get(ref_key)
                            instruct = "male" if base == "male" else "female"
                            vid = voice_ids.get(ref_key, "")
                            ref_hash = (draft.get("refHash") or {}).get(ref_key, "")
                            role_seed = ref_seed_cfg.get(base)
                            if not isinstance(role_seed, int):
                                role_seed = voice_catalog.stable_seed_for_voice(
                                    ref_hash=ref_hash,
                                    role=base,
                                )
                            ckey = _cue_cache_key(
                                provider="omnivoice",
                                model=settings.OMNIVOICE_MODEL_ID,
                                voice=role,
                                rate=f"{rate:.3f}",
                                text=entry["text"],
                                max_duration_ms=entry["max_duration_ms"],
                                ref_hash=ref_hash,
                            )
                            cached = _read_cached_pcm(cache_root, ckey)
                            if cached is not None:
                                samples = cached
                                _collect_qc(entry, _read_cached_qc(cache_root, ckey))
                            else:
                                cue_qc: dict[int, dict] = {}
                                try:
                                    samples = await tts_omnivoice.synthesize_omnivoice_cue_pcm(
                                        client=client,
                                        api_url=effective_url,
                                        api_key=effective_key,
                                        text=entry["text"],
                                        ref_audio_path=ref_path,
                                        ref_text=(ref_text_cfg.get(ref_key) or "").strip() if ref_path else "",
                                        voice_id=vid,
                                        instruct="" if (vid or ref_path) else instruct,
                                        speed=rate,
                                        max_duration_ms=entry["max_duration_ms"],
                                        temp_dir=root,
                                        cue_index=entry["cue_index"],
                                        seed=role_seed,
                                        expected_role=base,
                                        max_natural_atempo=market_max_atempo,
                                        condense_text_fn=_condense_for_market,
                                        enable_qc=True,
                                        qc_sink=cue_qc,
                                        gpu_slot=_tts_slot,
                                    )
                                except tts_common.DurationExceededError:
                                    raise LineTooLong(entry["line"]) from None
                                except tts_common.TtsEngineError as err:
                                    raise ReviewError(str(err)) from err
                                if not samples:
                                    _flag_no_audio(entry)
                                if samples and role != base:
                                    samples = climax_voice.apply_gain_pcm(samples, float(climax_cfg.get("gainDb") or 0.0))
                                if samples:
                                    _write_cached_pcm(cache_root, ckey, samples)
                                    qc_record = cue_qc.get(int(entry["cue_index"]))
                                    if qc_record:
                                        _write_cached_qc(cache_root, ckey, qc_record)
                                    _collect_qc(entry, qc_record)
                            if samples:
                                _mix_into_track(audio, entry["line"]["start"] * 48, samples)
                            completed += len(entry["lines"])
                            if on_progress is not None:
                                await on_progress(completed, total_spoken, "synthesizing")
                    end_ms = max(max(line["end"] for line in lines), round((task.duration or 0) * 1000))
                    audio.truncate(end_ms * 48)
                _write_qc_report(task, market, qc_records, checked=total_spoken)
                logger.info(
                    "event=tts_synthesized task_id=%s market=%s cues=%d lane_wait_s=%.3f",
                    task.id,
                    getattr(market, "code", ""),
                    len(cue_entries),
                    lane_wait_s,
                )
            finally:
                for batch_task, _chunk, _qc in in_flight:
                    batch_task.cancel()
                await asyncio.gather(*(t for t, _c, _q in in_flight), return_exceptions=True)
                if client is not None:
                    await client.aclose()
        elif provider == "gemini_tts":
            voices = draft.get("voiceIds") or {}
            rate = float(draft.get("rate") or 1.0)
            effective_key = (gemini_api_key or "").strip() or settings.GEMINI_API_KEY
            effective_model = (
                (gemini_tts_model or "").strip()
                or (draft.get("model") or "").strip()
                or settings.GEMINI_TTS_MODEL
            )
            semaphore = asyncio.Semaphore(max(1, int(settings.GEMINI_TTS_CONCURRENCY)))
            async with httpx.AsyncClient() as client:
                with pcm.open("w+b") as audio:
                    async def _synth_gemini(pos: int, idx: int) -> tuple[dict, bytes]:
                        line = lines[idx]
                        role = draft["voices"][str(line["speaker"])]
                        default_voice = (
                            tts_gemini.DEFAULT_GEMINI_VOICE_MALE
                            if role == "male"
                            else tts_gemini.DEFAULT_GEMINI_VOICE_FEMALE
                        )
                        voice_name = (voices.get(role) or "").strip() or default_voice
                        climax_style = (
                            str(climax_cfg.get("geminiStyle") or "")
                            if climax_voice.is_climax_line(line, climax_cfg)
                            else ""
                        )
                        spoken_text = speakable_text(line.get("text"))
                        cue_ms = max(200, int(line["end"] - line["start"]))
                        if pos + 1 < len(spoken_indices):
                            next_start = int(lines[spoken_indices[pos + 1]]["start"])
                            max_allowed_end = min(
                                line["end"] + SLOT_MAX_SPILLOVER_MS,
                                max(line["end"], next_start - 40),
                            )
                        else:
                            max_allowed_end = line["end"] + SLOT_MAX_SPILLOVER_MS
                        max_duration_ms = max(cue_ms, int(max_allowed_end - line["start"]))
                        ckey = _cue_cache_key(
                            provider="gemini_tts",
                            model=effective_model,
                            voice=voice_name + ("|climax:" + climax_style if climax_style else ""),
                            rate=f"{rate:.3f}",
                            text=spoken_text,
                            max_duration_ms=max_duration_ms,
                        )
                        cached = _read_cached_pcm(cache_root, ckey)
                        if cached is not None:
                            return line, cached
                        async with semaphore:
                            if usage_collector is not None:
                                usage_collector["characters"] = (
                                    usage_collector.get("characters", 0) + len(spoken_text)
                                )
                            try:
                                samples = await tts_gemini.synthesize_gemini_tts_pcm(
                                    client=client,
                                    api_key=effective_key,
                                    model=effective_model,
                                    text=spoken_text,
                                    voice_name=voice_name,
                                    rate=rate,
                                    style=climax_style,
                                    max_duration_ms=max_duration_ms,
                                    temp_dir=root,
                                    cue_index=idx,
                                    usage_out=usage_collector,
                                )
                            except tts_common.DurationExceededError:
                                target_chars = max(8, int((max_duration_ms / 1000.0) * 14.0))
                                shortened = (
                                    await condense_single_cue_text(
                                        spoken_text,
                                        max_chars=target_chars,
                                        target_language=getattr(market, "target_language", None),
                                    )
                                    if len(spoken_text) > target_chars
                                    else None
                                )
                                if shortened:
                                    logger.warning(
                                        "Auto-condensed long Gemini TTS cue at %.2fs (%d -> %d chars)",
                                        line["start"] / 1000.0,
                                        len(spoken_text),
                                        len(shortened),
                                    )
                                    if usage_collector is not None:
                                        usage_collector["characters"] = (
                                            usage_collector.get("characters", 0) + len(shortened)
                                        )
                                    try:
                                        samples = await tts_gemini.synthesize_gemini_tts_pcm(
                                            client=client,
                                            api_key=effective_key,
                                            model=effective_model,
                                            text=shortened,
                                            voice_name=voice_name,
                                            rate=rate,
                                            style=climax_style,
                                            max_duration_ms=max_duration_ms,
                                            temp_dir=root,
                                            cue_index=idx,
                                            allow_graceful_truncate=True,
                                            usage_out=usage_collector,
                                        )
                                    except tts_common.DurationExceededError:
                                        raise LineTooLong(line) from None
                                    except tts_common.GeminiEmptyAudioError as err:
                                        logger.warning(
                                            "Skipping condensed Gemini TTS cue at %.2fs (%r): finish_reason=%s block_reason=%s",
                                            line["start"] / 1000.0,
                                            shortened[:80],
                                            err.finish_reason or "unknown",
                                            err.block_reason or "none",
                                        )
                                        samples = b""
                                    except tts_common.TtsEngineError as err:
                                        raise ReviewError(str(err)) from err
                                else:
                                    if usage_collector is not None:
                                        usage_collector["characters"] = (
                                            usage_collector.get("characters", 0) + len(spoken_text)
                                        )
                                    try:
                                        samples = await tts_gemini.synthesize_gemini_tts_pcm(
                                            client=client,
                                            api_key=effective_key,
                                            model=effective_model,
                                            text=spoken_text,
                                            voice_name=voice_name,
                                            rate=rate,
                                            style=climax_style,
                                            max_duration_ms=max_duration_ms,
                                            temp_dir=root,
                                            cue_index=idx,
                                            allow_graceful_truncate=True,
                                            usage_out=usage_collector,
                                        )
                                    except tts_common.DurationExceededError:
                                        raise LineTooLong(line) from None
                                    except tts_common.GeminiEmptyAudioError as err:
                                        logger.warning(
                                            "Skipping truncated Gemini TTS cue at %.2fs (%r): finish_reason=%s block_reason=%s",
                                            line["start"] / 1000.0,
                                            spoken_text[:80],
                                            err.finish_reason or "unknown",
                                            err.block_reason or "none",
                                        )
                                        samples = b""
                                    except tts_common.TtsEngineError as err:
                                        raise ReviewError(str(err)) from err
                            except tts_common.GeminiEmptyAudioError as empty_err:
                                rewritten = (
                                    await condense_single_cue_text(
                                        spoken_text,
                                        max_chars=max(16, len(spoken_text)),
                                        target_language=getattr(market, "target_language", None),
                                        force_translate=True,
                                    )
                                    if settings.ANTHROPIC_API_KEY
                                    else None
                                )
                                if rewritten and rewritten.strip() and rewritten.strip() != spoken_text:
                                    logger.warning(
                                        "Rewrote empty-audio Gemini TTS cue at %.2fs (%r -> %r)",
                                        line["start"] / 1000.0,
                                        spoken_text[:60],
                                        rewritten[:60],
                                    )
                                    if usage_collector is not None:
                                        usage_collector["characters"] = (
                                            usage_collector.get("characters", 0) + len(rewritten)
                                        )
                                    try:
                                        samples = await tts_gemini.synthesize_gemini_tts_pcm(
                                            client=client,
                                            api_key=effective_key,
                                            model=effective_model,
                                            text=rewritten,
                                            voice_name=voice_name,
                                            rate=rate,
                                            style=climax_style,
                                            max_duration_ms=max_duration_ms,
                                            temp_dir=root,
                                            cue_index=idx,
                                            allow_graceful_truncate=True,
                                            usage_out=usage_collector,
                                        )
                                    except tts_common.DurationExceededError:
                                        raise LineTooLong(line) from None
                                    except tts_common.GeminiEmptyAudioError as retry_err:
                                        logger.warning(
                                            "Skipping Gemini TTS cue after rewrite at %.2fs (%r): finish_reason=%s block_reason=%s",
                                            line["start"] / 1000.0,
                                            spoken_text[:80],
                                            retry_err.finish_reason or "unknown",
                                            retry_err.block_reason or "none",
                                        )
                                        samples = b""
                                    except tts_common.TtsEngineError as err:
                                        raise ReviewError(str(err)) from err
                                else:
                                    logger.warning(
                                        "Skipping Gemini TTS cue at %.2fs (%r): finish_reason=%s block_reason=%s",
                                        line["start"] / 1000.0,
                                        spoken_text[:80],
                                        empty_err.finish_reason or "unknown",
                                        empty_err.block_reason or "none",
                                    )
                                    samples = b""
                            except tts_common.TtsEngineError as err:
                                raise ReviewError(str(err)) from err
                        _write_cached_pcm(cache_root, ckey, samples)
                        return line, samples

                    tasks = [
                        asyncio.create_task(_synth_gemini(pos, idx))
                        for pos, idx in enumerate(spoken_indices)
                    ]
                    try:
                        for fut in asyncio.as_completed(tasks):
                            line, samples = await fut
                            if samples:
                                _mix_into_track(audio, line["start"] * 48, samples)
                            completed += 1
                            if on_progress is not None:
                                await on_progress(completed, total_spoken, "synthesizing")
                    except BaseException:
                        for t in tasks:
                            if not t.done():
                                t.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
                        raise
                    end_ms = max(max(line["end"] for line in lines), round((task.duration or 0) * 1000))
                    audio.truncate(end_ms * 48)
        elif provider == tts_vina.PROVIDER:
            entries = group_cue_entries(
                [
                    {
                        "cue_index": idx,
                        "line": lines[idx],
                        "role": climax_voice.role_for_line(
                            draft["voices"][str(lines[idx]["speaker"])], lines[idx], climax_cfg
                        ),
                        "text": speakable_text(lines[idx].get("text")),
                    }
                    for idx in spoken_indices
                ],
                spillover_ms=SLOT_MAX_SPILLOVER_MS,
            )
            with pcm.open("w+b") as audio:
                async def _place(entry: dict, samples: bytes) -> None:
                    nonlocal completed
                    if samples:
                        _mix_into_track(audio, entry["line"]["start"] * 48, samples)
                    else:
                        _flag_no_audio(entry)
                    completed += len(entry["lines"])
                    if on_progress is not None:
                        await on_progress(completed, total_spoken, "synthesizing")

                await narration_vina.synthesize_entries(
                    entries, draft=draft, market=market, cache_root=cache_root, on_clip=_place
                )
                end_ms = max(max(line["end"] for line in lines), round((task.duration or 0) * 1000))
                audio.truncate(end_ms * 48)
            _write_qc_report(task, market, qc_records, checked=total_spoken)
        else:
            raise ReviewError("Nhà cung cấp giọng đọc của bản này không còn được hỗ trợ. Hãy chọn lại ở bước Giọng đọc.")
        if on_progress is not None:
            await on_progress(total_spoken, total_spoken, "encoding")
        await speakers.command(
            resolve_ffmpeg_bin(),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "s16le",
            "-ar",
            "24000",
            "-ac",
            "1",
            "-i",
            pcm,
            "-af",
            "alimiter=limit=0.95:attack=5:release=50",
            *hardware_policy.ffmpeg_thread_args(),
            "-c:a",
            "libmp3lame",
            # FFmpeg's default for 24 kHz mono is 32 kbps, which sounds harsh once the
            # render re-encodes this file to AAC.
            "-b:a",
            NARRATION_MP3_BITRATE,
            output,
            timeout=900,
        )
        output.replace(dest)
        readable_dest = export_path(task, market)
        if readable_dest is not None:
            try:
                readable_dest.parent.mkdir(parents=True, exist_ok=True)
                tmp_export = readable_dest.with_suffix(".mp3.tmp")
                shutil.copy2(dest, tmp_export)
                tmp_export.replace(readable_dest)
            except OSError:
                logger.warning("Failed to export readable narration MP3 to %s", readable_dest)
        clear_cue_cache_keep_qc_report(cache_root)
