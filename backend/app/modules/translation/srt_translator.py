"""Step 2 SRT translation orchestration (per task/market run) and public entry point.

Implementation lives in sibling modules; names other modules use are re-exported here.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import time
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from backend.app.models.narration import Narration
from backend.app.modules.speakers import speaker_review

from backend.app.core.config import settings
from backend.app.core import local_db
from backend.app.core.database import AsyncSessionLocal
from backend.app.models.market import Market
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import batch_state
from backend.app.modules.translation import film_characters, film_extraction, glossary_service
from backend.app.modules.pipeline import job_tracker
from backend.app.modules.markets import market_service
from backend.app.shared import media_processor
from backend.app.shared.market_machine_settings import with_machine_settings
from backend.app.shared.srt_utils import (
    SrtCue,
    parse_srt_cues,
    render_srt_cues,
)
from backend.app.modules.pipeline.transvoice_logs import safe_record_event_log
from backend.app.modules.translation.translation_prompt import (
    estimate_claude_cost_usd,
    render_market_translation_prompt,
)
from backend.app.modules.translation.translation_state import (
    TranslationPausedError,
    WAITING_NAMES,
    _ACTIVE_TRANSLATION_KEYS,
    _PAUSED_TRANSLATION_KEYS,
    _derive_aggregate_translation_state,
    _retry_db_write,
    _update_task_market_translation,
    has_market_status,
    is_translation_active,
    move_market_status,
    recover_orphaned_translations,
    request_pause_translation,
)
from backend.app.modules.translation.claude_client import (
    SrtTranslationError,
    build_translation_chain,
    translation_chain_signature,
)
from backend.app.modules.translation.translation_engine import (
    TRANSLATION_BATCH_SIZE,
    TranslationExecutionResult,
    condense_single_cue_text,
    translate_srt_cues_with_claude,
)
from backend.app.modules.translation.translation_cue_context import (
    SLOT_MAX_SPILLOVER_SEC,
    compute_cue_slot_sec,
    load_speaker_roles_for_srt,
)
from backend.app.modules.translation.translated_srt_files import (
    resolve_translated_srt_for_market,
    resolve_translated_srt_path,
)
from backend.app.modules.translation.translation_batch_cache import (
    translation_cache_dir,
)
from backend.app.modules.translation.srt_compare import (
    build_task_srt_compare,
)

# Public names used by other modules (re-exported from the sibling modules above).
__all__ = [
    "MarketTranslation",
    "SrtTranslationError",
    "TranslationPausedError",
    "_derive_aggregate_translation_state",
    "build_task_srt_compare",
    "count_waiting",
    "build_translation_chain",
    "compute_cue_slot_sec",
    "condense_single_cue_text",
    "is_translation_active",
    "load_speaker_roles_for_srt",
    "recover_orphaned_translations",
    "record_translation_usage",
    "request_pause_translation",
    "resolve_translated_srt_for_market",
    "resume_all_waiting",
    "resume_waiting",
    "run_task_translation",
    "run_task_translations_for_markets",
    "translate_srt_cues_with_claude",
    "translate_text_for_market",
]

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class MarketTranslation:
    result: TranslationExecutionResult
    glossary_count: int
    # Finished batches of this job and market. The caller removes it once the output is saved.
    cache_root: Path


async def translate_text_for_market(
    original_text: str,
    cues: list[SrtCue],
    *,
    job_id: UUID,
    market: Market,
    prompt_template: str,
    provider_configs: list,
    data_dir: Path,
    speaker_roles: dict[int, str] | None = None,
    characters_block: str = "",
    on_progress: Callable[[int], Awaitable[None]],
    should_pause: Callable[[], bool],
) -> MarketTranslation:
    """Translate cues for one market: prompt, glossary, resumable cache and provider chain.

    Shared by the video pipeline and standalone SRT jobs. `market` must already carry this
    machine's reading settings.
    """
    system_prompt = render_market_translation_prompt(
        prompt_template,
        target_language=market.target_language,
        chars_per_second=market.chars_per_second,
        lang_notes=market.lang_notes,
    )
    if characters_block:
        system_prompt = f"{system_prompt}\n{characters_block}"
    glossary_count = 0
    try:
        async with AsyncSessionLocal() as glossary_db:
            glossary_block, glossary_count = await glossary_service.build_glossary_prompt_block(
                glossary_db,
                market_id=market.id,
                source_text="\n".join(cue.text for cue in cues),
            )
        if glossary_block:
            system_prompt = f"{system_prompt}\n{glossary_block}"
    except Exception as glossary_err:
        logger.warning(
            "Glossary lookup skipped for task %s market %s: %s",
            job_id,
            market.code,
            glossary_err,
        )
    if glossary_count:
        logger.info(
            "Injected %d glossary terms into Step 2 prompt (task=%s market=%s)",
            glossary_count,
            job_id,
            market.code,
        )

    speaker_sig = (
        hashlib.sha256(
            json.dumps(sorted(speaker_roles.items()), ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:12]
        if speaker_roles
        else "nospeaker"
    )
    if speaker_roles:
        logger.info(
            "Loaded %d speaker gender tags for Step 2 translation (task=%s market=%s)",
            len(speaker_roles),
            job_id,
            market.code,
        )

    chain_signature = translation_chain_signature(provider_configs)
    cache_hash = hashlib.sha256(
        f"{original_text}\0{system_prompt}\0{chain_signature}\0{TRANSLATION_BATCH_SIZE}\0slot:{SLOT_MAX_SPILLOVER_SEC}\0{speaker_sig}\0align:1".encode(
            "utf-8"
        )
    ).hexdigest()[:24]
    batch_cache_dir = translation_cache_dir(data_dir, job_id, market.id, cache_hash)

    result = await translate_srt_cues_with_claude(
        cues,
        system_prompt=system_prompt,
        chars_per_second=market.chars_per_second,
        api_key=settings.ANTHROPIC_API_KEY,
        model_name=settings.CLAUDE_TRANSLATION_MODEL,
        input_cost_per_mtok=settings.CLAUDE_INPUT_COST_PER_MTOK,
        output_cost_per_mtok=settings.CLAUDE_OUTPUT_COST_PER_MTOK,
        on_progress=on_progress,
        cache_dir=batch_cache_dir,
        should_pause=should_pause,
        speaker_roles=speaker_roles or None,
        provider_chain=build_translation_chain(provider_configs),
        target_language=market.target_language,
        market_code=market.code,
    )
    return MarketTranslation(result, glossary_count, batch_cache_dir.parent)


async def record_translation_usage(
    db: AsyncSession,
    result: Any,
    *,
    user_id: UUID,
    market_id: UUID,
    job_id: UUID,
    service_type: str = "translation",
) -> None:
    """Add one cost row per provider in `result.provider_usage` that was really used."""
    for usage in result.provider_usage:
        if (
            usage.input_tokens <= 0
            and usage.cache_write_tokens <= 0
            and usage.cache_read_tokens <= 0
            and usage.output_tokens <= 0
        ):
            continue
        await market_service.record_api_usage(
            db,
            user_id=user_id,
            service_type=service_type,
            provider=usage.provider,
            model_name=usage.model,
            cost_usd=usage.cost_usd,
            input_tokens=usage.input_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            output_tokens=usage.output_tokens,
            market_id=market_id,
            task_id=job_id,
        )


async def run_task_translation(
    task_id: UUID,
    *,
    actor_user_id: UUID | None = None,
    market_id: UUID | None = None,
) -> None:
    """Background execution of Step 2 SRT translation via Claude for one target market."""
    resolved_market_id = market_id
    if resolved_market_id is None:
        async with local_db.LocalAsyncSessionLocal() as db:
            task = (
                await db.execute(select(DubTask).where(DubTask.id == task_id))
            ).scalar_one_or_none()
            if task is None:
                return
            if task.target_market_id is not None:
                resolved_market_id = task.target_market_id
            elif task.target_market_ids:
                resolved_market_id = UUID(str(task.target_market_ids[0]))
    if resolved_market_id is None:
        async with local_db.LocalAsyncSessionLocal() as db:
            task = (
                await db.execute(select(DubTask).where(DubTask.id == task_id))
            ).scalar_one_or_none()
            if task is not None:
                task.translate_status = "failed"
                task.translate_error_message = (
                    "Vui lòng chọn thị trường mục tiêu trước khi dịch."
                )
                task.updated_at = datetime.now(timezone.utc)
                await batch_state.emit_task_update(db, task)
                await db.commit()
        return

    run_key = (task_id, resolved_market_id)
    if run_key in _ACTIVE_TRANSLATION_KEYS:
        return
    _ACTIVE_TRANSLATION_KEYS.add(run_key)
    film_id = None
    try:
        film_id = await _execute_task_translation(
            task_id,
            market_id=resolved_market_id,
            actor_user_id=actor_user_id,
        )
    finally:
        _ACTIVE_TRANSLATION_KEYS.discard(run_key)
        _PAUSED_TRANSLATION_KEYS.discard(run_key)
    if film_id is not None:
        # However it ended, another episode may be able to go on now.
        resume_waiting(film_id, resolved_market_id)


_RESUMES: dict[tuple[UUID, UUID], asyncio.Task[None]] = {}
_RESUME_AGAIN: set[tuple[UUID, UUID]] = set()
_RESUME_POLL_SECONDS = 3
_RESUME_MAX_FAILURES = 5


def resume_waiting(film_id: UUID, market_id: UUID) -> asyncio.Task[None]:
    """Start the episodes that wait for this table, one after another, once it lets them.

    Harmless to call at any time. While a table is being built it keeps watching, so that a
    builder that dies in the other process does not leave its film waiting for ever.
    """
    key = (film_id, market_id)
    running = _RESUMES.get(key)
    if running is not None and not running.done():
        _RESUME_AGAIN.add(key)
        return running
    _RESUMES[key] = asyncio.create_task(_resume_waiting(film_id, market_id))
    return _RESUMES[key]


async def _resume_waiting(film_id: UUID, market_id: UUID) -> None:
    failures = 0
    while failures < _RESUME_MAX_FAILURES:
        try:
            if await _start_waiting_episodes(film_id, market_id):
                return
            failures = 0
        except Exception:  # A busy database must not end the waiting of a whole film.
            failures += 1
            logger.exception("Could not start the waiting episodes of film %s market %s", film_id, market_id)
            await asyncio.sleep(_RESUME_POLL_SECONDS)


async def _start_waiting_episodes(film_id: UUID, market_id: UUID) -> bool:
    """One round. Returns True when nothing is left to start or to watch."""
    key = (film_id, market_id)
    _RESUME_AGAIN.discard(key)
    table = await film_characters.load_table(film_id, market_id) or film_characters.Table()
    waiting = [] if table.status == "review" else await _waiting_episodes(film_id, market_id)
    if not waiting:
        return key not in _RESUME_AGAIN
    if table.status == "none":
        if table.claimed:
            await asyncio.sleep(_RESUME_POLL_SECONDS)
            return False
        waiting = waiting[:1]  # This one builds the table, the others go on waiting for it.
    # All of them first, so that the list shows at once what an approval started.
    queued = []
    try:
        for episode in waiting:
            if await move_market_status(episode, market_id, WAITING_NAMES, "queued"):
                queued.append(episode)
    finally:
        for episode in queued:
            await _run_queued_episode(episode, market_id)
    return False


async def _run_queued_episode(task_id: UUID, market_id: UUID) -> None:
    """Translate one episode unless it was stopped meanwhile. A failure is its own, not the film's."""
    try:
        while is_translation_active(task_id, market_id):  # The run that made it wait is just ending.
            await asyncio.sleep(0.05)
        if await _retry_db_write(
            "start of a waiting episode",
            lambda: move_market_status(task_id, market_id, "queued", "translating"),
        ):
            await run_task_translation(task_id, market_id=market_id)
    except Exception:
        logger.exception("Could not translate waiting episode %s market %s", task_id, market_id)
        with suppress(Exception):
            await _retry_db_write(
                "failure of a waiting episode",
                lambda: _update_task_market_translation(
                    task_id,
                    market_id,
                    status="failed",
                    error_message="Không bắt đầu dịch được. Vui lòng bấm Dịch lại.",
                ),
            )


def _waits_for(market_id: UUID | str):
    return func.json_extract(DubTask.market_translations, f'$."{market_id}".status') == WAITING_NAMES


async def _waiting_episodes(film_id: UUID, market_id: UUID) -> list[UUID]:
    async with local_db.LocalAsyncSessionLocal() as db:
        found = await db.execute(
            select(DubTask.id)
            .where(DubTask.film_id == film_id, _waits_for(market_id))
            .order_by(DubTask.created_at, DubTask.file_name)
        )
        return list(found.scalars().all())


async def count_waiting(film_id: UUID, market_id: UUID) -> int:
    async with local_db.LocalAsyncSessionLocal() as db:
        waiting = select(func.count()).select_from(DubTask).where(DubTask.film_id == film_id, _waits_for(market_id))
        return (await db.execute(waiting)).scalar_one()


async def resume_all_waiting() -> None:
    """At startup: go on where the last run stopped. Tables under review keep waiting."""
    async with local_db.LocalAsyncSessionLocal() as db:
        episodes = (await db.execute(select(DubTask).where(DubTask.film_id.is_not(None)))).scalars().all()
    for episode in episodes:
        for market_id, entry in (episode.market_translations or {}).items():
            if isinstance(entry, dict) and entry.get("status") == WAITING_NAMES:
                resume_waiting(episode.film_id, UUID(market_id))


async def run_task_translations_for_markets(
    task_id: UUID,
    market_ids: list[UUID],
    *,
    actor_user_id: UUID | None = None,
) -> None:
    """Execute Step 2 SRT translation concurrently across multiple selected markets."""
    unique_ids: list[UUID] = []
    seen: set[UUID] = set()
    for mid in market_ids:
        if mid not in seen:
            seen.add(mid)
            unique_ids.append(mid)
    if not unique_ids:
        return
    await asyncio.gather(
        *(
            run_task_translation(
                task_id,
                actor_user_id=actor_user_id,
                market_id=mid,
            )
            for mid in unique_ids
        )
    )


async def _record_names_usage(
    usage: list, *, task_id: UUID, user_id: UUID, market: Market, video_name: str
) -> None:
    """Reading the characters costs money too, also when it failed halfway."""
    if not usage:
        return
    try:
        async with AsyncSessionLocal() as db:
            await record_translation_usage(
                db, SimpleNamespace(provider_usage=usage), user_id=user_id, market_id=market.id, job_id=task_id
            )
            await db.commit()
    except Exception as exc:
        logger.warning("Could not record the cost of reading characters for task %s: %s", task_id, exc)
    await job_tracker.record_job_run_milestone(
        task_id=task_id,
        user_id=user_id,
        video_name=video_name,
        market_codes=[market.code],
        current_stage="translate",
        status="running",
        delta_cost_usd=sum(entry.cost_usd for entry in usage),
    )


async def _log_names(
    names: film_extraction.EpisodeNames, *, task_id: UUID, user_id: UUID, market: Market
) -> None:
    if names.problem is not None:
        level, message = "warning", (
            f"Không đọc được nhân vật mới ({market.code}), dịch với bảng hiện có: {names.problem[:300]}"
        )
    elif names.waiting and names.added:
        level, message = "info", f"Đã lập bảng nhân vật {names.added} dòng ({market.code}), chờ duyệt."
    elif names.added:
        level, message = "info", f"Đã thêm {names.added} nhân vật mới vào bảng ({market.code})."
    else:
        return
    try:
        async with AsyncSessionLocal() as db:
            await safe_record_event_log(
                db, level=level, event_type="film_characters_read", message=message, actor_id=user_id, task_id=task_id
            )
            await db.commit()
    except Exception as exc:  # The table is already saved.
        logger.warning("Could not log the character table of task %s: %s", task_id, exc)


async def _execute_task_translation(
    task_id: UUID,
    *,
    market_id: UUID,
    actor_user_id: UUID | None = None,
) -> UUID | None:
    """Internal implementation of Step 2 SRT translation for a specific (task_id, market_id).

    Returns the film whose character table the video used or waits for.
    """
    run_key = (task_id, market_id)
    async with local_db.LocalAsyncSessionLocal() as ldb:
        task = (
            await ldb.execute(select(DubTask).where(DubTask.id == task_id))
        ).scalar_one_or_none()
        if task is None:
            return None
        film_id = task.film_id
        task_user_id = task.user_id
        task_file_name = task.file_name
        task_folder = task.resolved_output_folder_id or task.target_output_folder_id
        task_status = task.status
        task_source_type = task.source_type
        task_duration_sec = task.duration
        task_pipeline_steps = list(task.pipeline_steps or [])
    async with AsyncSessionLocal() as cloud_db:
        market = (
            await cloud_db.execute(select(Market).where(Market.id == market_id))
        ).scalar_one_or_none()
        global_cfg = await market_service.get_global_config(cloud_db)
        global_cfg_row = await market_service._get_or_create_global_config(cloud_db)
        provider_configs = market_service.resolve_translation_provider_configs(global_cfg_row)
    chain_signature = translation_chain_signature(provider_configs)
    primary_model = next(
        (p.model for p in provider_configs if p.usable),
        settings.CLAUDE_TRANSLATION_MODEL,
    )

    if task_status != "completed":
        await _update_task_market_translation(
            task_id,
            market_id,
            status="failed",
            error_message="Video chưa hoàn tất Bước 1 (tách SRT) nên chưa thể dịch.",
        )
        return film_id

    if market is None:
        await _update_task_market_translation(
            task_id,
            market_id,
            status="failed",
            error_message="Không tìm thấy thị trường mục tiêu đã chọn.",
        )
        return film_id
    market = with_machine_settings(market)

    data_dir = Path(settings.MEDIA_DATA_DIR).resolve()
    original_srt_path = media_processor.resolve_srt_file_path(
        data_dir,
        task_file_name,
        folder_name=task_folder,
    )
    if not original_srt_path.is_file():
        original_srt_path = media_processor.resolve_srt_file_path(
            data_dir, task_file_name
        )
    if not original_srt_path.is_file():
        await _update_task_market_translation(
            task_id,
            market_id,
            status="failed",
            error_message="Không tìm thấy file phụ đề SRT gốc trong thư mục dữ liệu.",
        )
        return film_id

    translate_started = time.monotonic()
    try:
        await _update_task_market_translation(
            task_id,
            market_id,
            status="translating",
            progress_pct=5,
            clear_error=True,
        )
        async with AsyncSessionLocal() as log_db:
            await safe_record_event_log(
                log_db,
                level="info",
                event_type="task_translate_started",
                message=f"Bắt đầu dịch SRT sang {market.target_language} ({market.code}) bằng {primary_model}.",
                actor_id=actor_user_id or task_user_id,
                task_id=task_id,
                metadata={
                    "marketCode": market.code,
                    "targetLanguage": market.target_language,
                    "model": primary_model,
                    "providerChain": chain_signature,
                },
            )
            await log_db.commit()

        original_text = original_srt_path.read_text(encoding="utf-8")
        cues = parse_srt_cues(original_text)
        if not cues:
            raise SrtTranslationError("File SRT gốc không có dòng phụ đề hợp lệ.")

        async def _report_progress(pct: int) -> None:
            try:
                await _update_task_market_translation(
                    task_id,
                    market_id,
                    status="translating",
                    progress_pct=pct,
                )
            except Exception as progress_err:
                logger.warning(
                    "Best-effort translation progress DB update skipped for task %s market %s (pct=%d): %s",
                    task_id,
                    market_id,
                    pct,
                    progress_err,
                )

        speaker_roles = load_speaker_roles_for_srt(data_dir, task_id, original_text)
        _PAUSED_TRANSLATION_KEYS.discard(run_key)
        characters_block = ""
        if film_id is not None:
            async def _stopped() -> bool:
                # The stop may come from the other process, which only changes the row.
                return run_key in _PAUSED_TRANSLATION_KEYS or not await has_market_status(
                    task_id, market_id, "translating"
                )

            names_chain = build_translation_chain(provider_configs)
            try:
                names = await film_extraction.read_episode(
                    film_id=film_id,
                    task_id=task_id,
                    market=market,
                    original_text=original_text,
                    cues=cues,
                    chain=names_chain,
                    speaker_roles=speaker_roles,
                    should_stop=_stopped,
                )
            finally:
                await _record_names_usage(
                    names_chain.usage_breakdown(),
                    task_id=task_id,
                    user_id=actor_user_id or task_user_id,
                    market=market,
                    video_name=task_file_name,
                )
            await _log_names(names, task_id=task_id, user_id=actor_user_id or task_user_id, market=market)
            if names.waiting:
                await move_market_status(task_id, market_id, "translating", WAITING_NAMES)
                return film_id
            if await _stopped():
                raise TranslationPausedError(film_extraction.PAUSED_MESSAGE)
            characters_block = names.block
        translation = await translate_text_for_market(
            original_text,
            cues,
            job_id=task_id,
            market=market,
            prompt_template=global_cfg.translation_prompt_template,
            provider_configs=provider_configs,
            data_dir=data_dir,
            speaker_roles=speaker_roles,
            characters_block=characters_block,
            on_progress=_report_progress,
            should_pause=lambda: run_key in _PAUSED_TRANSLATION_KEYS,
        )
        result = translation.result
        glossary_count = translation.glossary_count

        translated_srt_text = render_srt_cues(result.cues)
        target_path = resolve_translated_srt_path(
            data_dir,
            task_file_name,
            market.code,
            folder_name=original_srt_path.parent.name,
        )
        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.with_suffix(".srt.tmp")
        tmp_path.write_text(translated_srt_text, encoding="utf-8")
        os.replace(tmp_path, target_path)
        shutil.rmtree(translation.cache_root, ignore_errors=True)

        rel_path = target_path.resolve().relative_to(data_dir).as_posix()

        async def _commit_finish_records() -> list[str]:
            async with local_db.LocalAsyncSessionLocal() as local_finish_db:
                fresh_task = (
                    await local_finish_db.execute(select(DubTask).where(DubTask.id == task_id))
                ).scalar_one_or_none()
                active_steps = list(fresh_task.pipeline_steps or []) if fresh_task else []
                active_markets = list(fresh_task.target_market_ids or []) if fresh_task else []
                market_still_selected = (
                    str(market.id) in active_markets
                    or (not active_markets and fresh_task and fresh_task.target_market_id == market.id)
                )
                if "tts" in active_steps and market_still_selected:
                    existing_narration = await local_finish_db.get(Narration, (task_id, market.id))
                    if existing_narration is None:
                        local_finish_db.add(
                            Narration(
                                task_id=task_id,
                                market_id=market.id,
                                volume=speaker_review.volume_id(create=True),
                                state="preparing",
                                version=1,
                                draft={},
                            )
                        )
                        next_ver = 1
                    elif existing_narration.state not in ("preparing", "queued", "running"):
                        existing_narration.state = "preparing"
                        existing_narration.message = None
                        existing_narration.version += 1
                        next_ver = existing_narration.version
                    else:
                        next_ver = existing_narration.version
                    try:
                        await batch_state.emit_narration_update(
                            local_finish_db,
                            user_id=task_user_id,
                            task_id=task_id,
                            market_id=market.id,
                            state="preparing",
                            version=next_ver,
                            message=None,
                        )
                    except Exception:
                        pass
                await local_finish_db.commit()

            async with AsyncSessionLocal() as cloud_finish_db:
                await record_translation_usage(
                    cloud_finish_db,
                    result,
                    user_id=actor_user_id or task_user_id,
                    market_id=market.id,
                    job_id=task_id,
                )
                await safe_record_event_log(
                    cloud_finish_db,
                    level="success",
                    event_type="task_translate_completed",
                    message=f"Đã dịch xong {len(result.cues)} câu thoại sang {market.target_language} ({market.code}, chi phí ${result.cost_usd:.4f}).",
                    actor_id=actor_user_id or task_user_id,
                    task_id=task_id,
                    metadata={
                        "marketCode": market.code,
                        "cueCount": len(result.cues),
                        "inputTokens": result.input_tokens,
                        "outputTokens": result.output_tokens,
                        "costUsd": result.cost_usd,
                        "model": result.model_name,
                        "providers": [u.provider for u in result.provider_usage],
                        "glossaryTerms": glossary_count,
                    },
                )
                await cloud_finish_db.commit()
            return active_steps

        active_steps_after = await _retry_db_write("translation finish records", _commit_finish_records)

        await _retry_db_write(
            "translation completed status",
            lambda: _update_task_market_translation(
                task_id,
                market_id,
                status="completed",
                progress_pct=100,
                translated_srt_path=rel_path,
                clear_error=True,
            ),
        )
        next_stage = "tts" if "tts" in active_steps_after else "completed"
        await job_tracker.record_job_run_milestone(
            task_id=task_id,
            user_id=actor_user_id or task_user_id,
            video_name=task_file_name,
            folder_name=task_folder,
            duration_sec=task_duration_sec,
            pipeline_steps=active_steps_after or task_pipeline_steps,
            market_codes=[market.code],
            current_stage=next_stage,
            status="running" if next_stage != "completed" else "completed",
            progress_pct=60 if next_stage != "completed" else 100,
            delta_cost_usd=float(result.cost_usd or 0.0),
            clear_error=True,
            stage_timings_update={
                f"translate_s:{market.code}": round(time.monotonic() - translate_started, 2)
            },
        )
    except TranslationPausedError as pause_err:
        _PAUSED_TRANSLATION_KEYS.discard(run_key)
        await _retry_db_write(
            "translation paused status",
            lambda: _update_task_market_translation(
                task_id,
                market_id,
                status="idle",
                error_message=str(pause_err),
            ),
        )
    except Exception as err:
        logger.exception("Step 2 translation failed for task %s market %s", task_id, market_id)
        try:
            await _retry_db_write(
                "translation failed status",
                lambda: _update_task_market_translation(
                    task_id,
                    market_id,
                    status="failed",
                    error_message=str(err)[:500],
                ),
            )
        except Exception as status_err:
            logger.warning(
                "Could not persist translation failed status for task %s market %s: %s",
                task_id,
                market_id,
                status_err,
            )
        try:
            async with AsyncSessionLocal() as err_db:
                await safe_record_event_log(
                    err_db,
                    level="error",
                    event_type="task_translate_failed",
                    message=f"Dịch phụ đề ({market.code}) thất bại: {str(err)[:300]}",
                    actor_id=actor_user_id or task_user_id,
                    task_id=task_id,
                )
                await err_db.commit()
        except Exception as log_err:
            logger.warning(
                "Could not record translation failed event log for task %s market %s: %s",
                task_id,
                market_id,
                log_err,
            )
        await job_tracker.record_job_run_milestone(
            task_id=task_id,
            user_id=actor_user_id or task_user_id,
            video_name=task_file_name,
            folder_name=task_folder,
            duration_sec=task_duration_sec,
            pipeline_steps=task_pipeline_steps,
            market_codes=[market.code],
            current_stage="translate",
            status="failed",
            error_message=str(err)[:500],
        )
    return film_id
