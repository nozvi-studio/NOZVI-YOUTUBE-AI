"""Translate SRT files that do not belong to a video: storage, run queue and compare view."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import shutil
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete as sql_delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.core.database import AsyncSessionLocal
from backend.app.models.market import Market
from backend.app.models.srt_job import SrtJob, SrtJobMarket
from backend.app.modules.markets import market_service
from backend.app.modules.pipeline.transvoice_logs import safe_record_event_log
from backend.app.modules.translation import characters
from backend.app.modules.translation.claude_client import build_translation_chain
from backend.app.modules.translation.srt_translator import (
    record_translation_usage,
    translate_text_for_market,
)
from backend.app.modules.translation.translation_cue_context import _cue_duration_sec
from backend.app.modules.translation.translation_state import TranslationPausedError, _retry_db_write
from backend.app.schemas.transvoice import (
    AvailableTranslationItem,
    CueMarketTranslation,
    SrtCompareCueResponse,
    TaskSrtCompareResponse,
)
from backend.app.shared import media_processor, sse_hub
from backend.app.shared.market_machine_settings import with_machine_settings
from backend.app.shared.srt_utils import SrtCue, parse_srt_cues, render_srt_cues

logger = logging.getLogger(__name__)

MAX_PARALLEL_MARKETS = 3
# Windows limits a full path to 260 characters and the name appears twice in it.
_MAX_FOLDER_CHARS = 60
_OLD_FOLDER = ".srt-jobs"
# Keeps the cost of these files apart from the videos in the shared usage table.
SERVICE_TYPE = market_service.SRT_SERVICE_TYPE
_INTERRUPTED_MESSAGE = "Việc dịch bị gián đoạn do app khởi động lại. Vui lòng bấm Dịch lại."


def _in_background(work: Awaitable[None]) -> None:
    task = asyncio.ensure_future(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


class SrtJobBusyError(RuntimeError):
    """The job still has a market queued or being translated."""


class SrtFileInUseError(RuntimeError):
    """Another program holds the file open; the message is shown to the user."""

    def __init__(self, path: Path) -> None:
        super().__init__(f"File {path.name} đang mở ở chương trình khác. Hãy đóng lại rồi thử lại.")


@dataclass(slots=True, eq=False)
class _Run:
    """One queued or running (job, market). The state lives in this process only."""

    started: bool = False
    translating: bool = False
    stop: bool = False


_runs: dict[tuple[UUID, UUID], _Run] = {}
# Keeps a large upload from hitting the provider's rate limit.
_slots = asyncio.Semaphore(MAX_PARALLEL_MARKETS)
# asyncio only keeps weak references to running tasks.
_tasks: set[asyncio.Task[None]] = set()


def _data_dir() -> Path:
    return Path(config_module.settings.MEDIA_DATA_DIR).resolve()


def _srt_root() -> Path:
    return _data_dir() / media_processor.STANDALONE_SRT_FOLDER


def job_dir(job: SrtJob) -> Path:
    if not job.folder_name:
        raise ValueError(f"SRT job {job.id} has no folder")
    return _srt_root() / job.folder_name


def source_path(job: SrtJob) -> Path:
    return job_dir(job) / f"{job.folder_name}.srt"


def translated_path(job: SrtJob, market_code: str) -> Path:
    safe_code = re.sub(r"[^A-Za-z0-9_-]+", "", market_code.upper()) or "TRANS"
    return job_dir(job) / f"{job.folder_name}.{safe_code}.srt"


def characters_path(job: SrtJob, market_code: str) -> Path:
    return translated_path(job, market_code).with_suffix(".csv")


def has_output(job: SrtJob, market_code: str) -> bool:
    """A finished translation stays usable while the market is translated again."""
    return translated_path(job, market_code).is_file()


def _reserve_folder(file_name: str) -> str:
    """Create a folder named after the file; a second file of that name gets " (2)"."""
    stem = media_processor.sanitize_output_basename(file_name)[:_MAX_FOLDER_CHARS].rstrip(" ._-")
    _srt_root().mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        name = stem if number == 1 else f"{stem} ({number})"
        try:
            (_srt_root() / name).mkdir()
            return name
        except FileExistsError:
            number += 1


def _write_cues(path: Path, cues: list[SrtCue]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".srt.tmp")
    tmp.write_text(render_srt_cues(cues), encoding="utf-8")
    try:
        os.replace(tmp, path)
    except PermissionError as exc:
        tmp.unlink(missing_ok=True)
        raise SrtFileInUseError(path) from exc


def _read_cues(path: Path) -> list[SrtCue]:
    return parse_srt_cues(path.read_text(encoding="utf-8")) if path.is_file() else []


async def _load_markets(cloud_db: AsyncSession) -> list[Market]:
    return list((await cloud_db.execute(select(Market))).scalars().all())


async def _load_setup(market_id: UUID) -> tuple[Market | None, str, list]:
    """The market, the shared prompt template and the provider chain."""
    async with AsyncSessionLocal() as cloud_db:
        market = await cloud_db.get(Market, market_id)
        config = await market_service.get_global_config(cloud_db)
        row = await market_service._get_or_create_global_config(cloud_db)
        providers = market_service.resolve_translation_provider_configs(row)
        return market, config.translation_prompt_template, providers


async def _emit(db: AsyncSession, job: SrtJob, row: SrtJobMarket) -> None:
    await sse_hub.emit_pg_notify(
        db,
        {
            "event": "srt_job_update",
            "type": "srt_job_update",
            "userId": str(job.user_id),
            "jobId": str(job.id),
            "marketId": str(row.market_id),
            "marketCode": row.market_code,
            "status": row.status,
            "progressPct": row.progress_pct,
            "errorMessage": row.error_message,
            "hasOutput": has_output(job, row.market_code),
            "costUsd": row.cost_usd,
        },
    )


async def _update_market(job_id: UUID, market_id: UUID, *, only_from: str | None = None, **values: Any) -> None:
    """Update one row and announce it. `only_from` skips the change when the status moved on."""
    async with local_db.LocalAsyncSessionLocal() as db:
        stmt = update(SrtJobMarket).where(
            SrtJobMarket.job_id == job_id, SrtJobMarket.market_id == market_id
        )
        if only_from is not None:
            stmt = stmt.where(SrtJobMarket.status == only_from)
        await db.execute(stmt.values(**values, updated_at=datetime.now(timezone.utc)))
        await db.commit()
        job = await db.get(SrtJob, job_id)
        row = await db.get(SrtJobMarket, (job_id, market_id))
        if job is not None and row is not None:
            await _emit(db, job, row)


async def create_job(
    db: AsyncSession, *, user_id: UUID, file_name: str, cues: list[SrtCue]
) -> SrtJob:
    job = SrtJob(
        id=uuid4(), user_id=user_id, file_name=file_name, cue_count=len(cues), folder_name=_reserve_folder(file_name)
    )
    folder = job_dir(job)
    try:
        await asyncio.to_thread(_write_cues, source_path(job), cues)
        db.add(job)
        await db.commit()
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return job


async def list_jobs(db: AsyncSession) -> list[tuple[SrtJob, list[SrtJobMarket]]]:
    jobs = (await db.execute(select(SrtJob).order_by(SrtJob.created_at.desc()))).scalars().all()
    rows = (
        await db.execute(select(SrtJobMarket).order_by(SrtJobMarket.market_code))
    ).scalars().all()
    by_job: dict[UUID, list[SrtJobMarket]] = {}
    for row in rows:
        by_job.setdefault(row.job_id, []).append(row)
    return [(job, by_job.get(job.id, [])) for job in jobs]


async def job_markets(db: AsyncSession, job_id: UUID) -> list[SrtJobMarket]:
    stmt = select(SrtJobMarket).where(SrtJobMarket.job_id == job_id).order_by(SrtJobMarket.market_code)
    return list((await db.execute(stmt.execution_options(populate_existing=True))).scalars().all())


async def queue_markets(db: AsyncSession, job: SrtJob, markets: Sequence[Market]) -> list[UUID]:
    """Queue the markets that are not already queued or running, and return their ids."""
    fresh = list({m.id: m for m in markets if (job.id, m.id) not in _runs}.values())
    runs = {market.id: _Run() for market in fresh}
    _runs.update({(job.id, market_id): run for market_id, run in runs.items()})
    try:
        for market in fresh:
            await db.merge(
                SrtJobMarket(
                    job_id=job.id,
                    market_id=market.id,
                    market_code=market.code,
                    status="queued",
                    progress_pct=0,
                    error_message=None,
                    updated_at=datetime.now(timezone.utc),
                )
            )
        await db.commit()
    except BaseException:
        for market in fresh:
            _runs.pop((job.id, market.id), None)
        raise
    # A cancel that came in before the commit found no waiting row to change.
    stopped = [market_id for market_id, run in runs.items() if run.stop]
    if stopped:
        await db.execute(
            update(SrtJobMarket)
            .where(
                SrtJobMarket.job_id == job.id,
                SrtJobMarket.market_id.in_(stopped),
                SrtJobMarket.status == "queued",
            )
            .values(status="idle")
        )
        await db.commit()
    for row in await job_markets(db, job.id):
        if row.market_id in runs:
            await _emit(db, job, row)
    return [market_id for market_id, run in runs.items() if not run.stop]


def start_markets(job_id: UUID, market_ids: Sequence[UUID], *, actor_user_id: UUID) -> None:
    """Run in the background, apart from the request.

    FastAPI's background tasks run one after another, so files sent together would wait for
    each other.
    """
    _in_background(run_markets(job_id, market_ids, actor_user_id=actor_user_id))


def log_event(
    job: SrtJob, actor_id: UUID, event_type: str, message: str, *, level: str = "info", **metadata: Any
) -> None:
    """Write to the shared activity log without making anyone wait for the cloud."""
    _in_background(_write_log(job.id, job.file_name, actor_id, event_type, message, level, metadata))


async def _write_log(
    job_id: UUID, file_name: str, actor_id: UUID, event_type: str, message: str, level: str, metadata: dict[str, Any]
) -> None:
    try:
        async with AsyncSessionLocal() as log_db:
            await safe_record_event_log(
                log_db, level=level, event_type=event_type, message=message, actor_id=actor_id,
                # The file name goes along: the log is in the cloud, the job only on this machine.
                task_id=job_id, metadata={"fileName": file_name, **metadata},
            )
            await log_db.commit()
    except Exception as exc:
        logger.warning("Event log skipped for SRT job %s: %s", job_id, exc)


async def run_markets(job_id: UUID, market_ids: Sequence[UUID], *, actor_user_id: UUID) -> None:
    await asyncio.gather(*(_run_market(job_id, mid, actor_user_id) for mid in market_ids))


async def _run_market(job_id: UUID, market_id: UUID, actor_user_id: UUID) -> None:
    key = (job_id, market_id)
    run = _runs.get(key)
    # Cancelled before it began, or a newer request already runs it.
    if run is None or run.started:
        return
    run.started = True
    report: Callable[[], Awaitable[None]] | None = None
    try:
        async with _slots:
            if run.stop:
                return
            run.translating = True
            report = await _translate(job_id, market_id, run, actor_user_id)
    finally:
        if _runs.get(key) is run:
            del _runs[key]
    # The job is free again by now: a slow cloud must not block a retry, a delete or the queue.
    if report is not None:
        await report()


async def _record_usage(result: Any, *, job_id: UUID, market_id: UUID, actor_user_id: UUID) -> None:
    try:
        async with AsyncSessionLocal() as cloud_db:
            await record_translation_usage(
                cloud_db, result, user_id=actor_user_id, market_id=market_id, job_id=job_id,
                service_type=SERVICE_TYPE,
            )
            await cloud_db.commit()
    except Exception as exc:
        logger.warning("Cost record skipped for SRT job %s: %s", job_id, exc)


async def _characters_block(
    job: SrtJob, market: Market, cues: list[SrtCue], providers: list, run: _Run, actor_user_id: UUID
) -> str:
    chain = build_translation_chain(providers)
    try:
        names = await characters.prepare_characters(
            characters_path(job, market.code),
            source_path(job),
            market=market,
            cues=cues,
            chain=chain,
            speaker_roles={},
            should_stop=lambda: run.stop,
        )
    finally:
        if usage := chain.usage_breakdown():
            cost = sum(entry.cost_usd for entry in usage)
            await _update_market(job.id, market.id, cost_usd=SrtJobMarket.cost_usd + cost)
            _in_background(_record_usage(
                SimpleNamespace(provider_usage=usage), job_id=job.id, market_id=market.id, actor_user_id=actor_user_id
            ))
    if names.problem is not None:
        log_event(
            job, actor_user_id, "srt_job_characters_skipped",
            f"Chưa đọc hoặc lưu được bảng nhân vật của file {job.file_name} ({market.code}), vẫn dịch tiếp: "
            f"{names.problem}",
            level="warning", marketCode=market.code,
        )
    return names.block


async def _translate(
    job_id: UUID, market_id: UUID, run: _Run, actor_user_id: UUID
) -> Callable[[], Awaitable[None]] | None:
    """Translate and save one market. Returns the cloud records still to be written."""
    async with local_db.LocalAsyncSessionLocal() as db:
        job = await db.get(SrtJob, job_id)
        row = await db.get(SrtJobMarket, (job_id, market_id))
    if job is None or row is None:
        return None
    code = row.market_code

    async def on_progress(pct: int) -> None:
        await _update_market(job_id, market_id, progress_pct=pct)

    try:
        await _update_market(job_id, market_id, only_from="queued", status="translating", progress_pct=5)
        market, prompt_template, providers = await _load_setup(market_id)
        if market is None:
            raise RuntimeError("Không tìm thấy thị trường đã chọn.")
        market = with_machine_settings(market)
        code = market.code
        source = source_path(job)
        if not source.is_file():
            raise RuntimeError("Không tìm thấy file SRT gốc.")
        original_text = source.read_text(encoding="utf-8")
        cues = parse_srt_cues(original_text)
        log_event(
            job, actor_user_id, "srt_job_translate_started",
            f"Bắt đầu dịch file {job.file_name} sang {market.target_language} ({code}).", marketCode=code,
        )

        characters_block = await _characters_block(
            job, market, cues, providers, run, actor_user_id
        )
        translation = await translate_text_for_market(
            original_text,
            cues,
            job_id=job_id,
            market=market,
            prompt_template=prompt_template,
            provider_configs=providers,
            data_dir=_data_dir(),
            characters_block=characters_block,
            on_progress=on_progress,
            should_pause=lambda: run.stop,
        )
        result = translation.result
        # An empty line would be left out of the file and shift every line after it.
        lines = [
            SrtCue(src.index, src.start, src.end, out.text if out.text.strip() else src.text)
            for src, out in zip(cues, result.cues, strict=True)
        ]
        await asyncio.to_thread(_write_cues, translated_path(job, code), lines)
        shutil.rmtree(translation.cache_root, ignore_errors=True)
        await _retry_db_write(
            "SRT job completed status",
            lambda: _update_market(
                job_id, market_id, status="completed", progress_pct=100, error_message=None,
                cost_usd=SrtJobMarket.cost_usd + result.cost_usd,
            ),
        )
    except TranslationPausedError:
        await _finish_stopped(job_id, market_id)
        return None
    except Exception as exc:
        if run.stop:
            await _finish_stopped(job_id, market_id)
            return None
        logger.exception("SRT job %s failed for market %s", job_id, market_id)
        message = str(exc)[:500]
        await _retry_db_write(
            "SRT job failed status",
            lambda: _update_market(job_id, market_id, status="failed", error_message=message),
        )
        return lambda: _write_log(
            job_id, job.file_name, actor_user_id, "srt_job_translate_failed",
            f"Dịch file {job.file_name} ({code}) thất bại: {message[:300]}", "error", {"marketCode": code},
        )

    async def report_success() -> None:
        await _record_usage(result, job_id=job_id, market_id=market_id, actor_user_id=actor_user_id)
        await _write_log(
            job_id, job.file_name, actor_user_id, "srt_job_translate_completed",
            f"Đã dịch xong {len(lines)} câu của file {job.file_name} sang {market.target_language} "
            f"({code}, chi phí ${result.cost_usd:.4f}).",
            "success", {"marketCode": code, "cueCount": len(lines), "costUsd": result.cost_usd},
        )

    return report_success


async def _finish_stopped(job_id: UUID, market_id: UUID) -> None:
    await _retry_db_write(
        "SRT job stopped status",
        lambda: _update_market(job_id, market_id, status="idle", error_message=None),
    )


async def cancel(db: AsyncSession, job: SrtJob) -> bool:
    """Drop queued markets at once; running ones stop after the batch already sent.

    Returns whether there was anything to stop.
    """
    running: list[UUID] = []
    for (job_id, market_id), run in list(_runs.items()):
        if job_id != job.id:
            continue
        run.stop = True
        if run.translating:
            running.append(market_id)
        else:
            del _runs[(job_id, market_id)]
    rows = update(SrtJobMarket).where(SrtJobMarket.job_id == job.id)
    now = datetime.now(timezone.utc)
    stopping = await db.execute(
        rows.where(SrtJobMarket.market_id.in_(running), SrtJobMarket.status.in_(("queued", "translating")))
        .values(status="stopping", updated_at=now)
    )
    # Nothing works on the other rows, even one left as "translating" by a failed write.
    dropped = await db.execute(
        rows.where(
            SrtJobMarket.market_id.not_in(running),
            SrtJobMarket.status.in_(("queued", "translating", "stopping")),
        ).values(status="idle", updated_at=now)
    )
    await db.commit()
    for row in await job_markets(db, job.id):
        if row.status in ("idle", "stopping"):
            await _emit(db, job, row)
    return stopping.rowcount + dropped.rowcount > 0


async def delete(db: AsyncSession, job: SrtJob) -> None:
    if any(job_id == job.id for job_id, _market in _runs):
        raise SrtJobBusyError(str(job.id))
    codes = [row.market_code for row in await job_markets(db, job.id)]
    # Files first, the source last: when one is in use the job stays and can be deleted later.
    made = (path(job, code) for code in codes for path in (translated_path, characters_path))
    for path in (*made, source_path(job)):
        try:
            path.unlink(missing_ok=True)
        except PermissionError as exc:
            raise SrtFileInUseError(path) from exc
    with suppress(OSError):
        # Only when empty: people may keep their own files next to the translations.
        job_dir(job).rmdir()
    await db.execute(sql_delete(SrtJobMarket).where(SrtJobMarket.job_id == job.id))
    await db.execute(sql_delete(SrtJob).where(SrtJob.id == job.id))
    await db.commit()
    cache = _data_dir() / ".translation-cache" / str(job.id)
    await asyncio.to_thread(shutil.rmtree, cache, ignore_errors=True)


async def _move_hidden_files(db: AsyncSession) -> None:
    """The first version kept files in .srt-jobs/<id>/. A file in use is moved on a later start."""
    for job in (await db.execute(select(SrtJob))).scalars().all():
        old = _data_dir() / _OLD_FOLDER / str(job.id)
        if not job.folder_name:
            # Saved before moving, so an interrupted move continues into the same folder.
            job.folder_name = _reserve_folder(job.file_name)
            await db.commit()
        if not old.is_dir():
            continue
        job_dir(job).mkdir(parents=True, exist_ok=True)
        for path in list(old.glob("*.srt")):
            target = source_path(job) if path.name == "source.srt" else translated_path(job, path.stem)
            try:
                os.replace(path, target)
            except OSError as exc:
                logger.warning("SRT file %s not moved yet: %s", path, exc)
        with suppress(OSError):
            old.rmdir()
    with suppress(OSError):
        (_data_dir() / _OLD_FOLDER).rmdir()


async def recover_interrupted_jobs() -> int:
    """On startup nothing runs yet, so every unfinished row belongs to the previous process."""
    now = datetime.now(timezone.utc)
    async with local_db.LocalAsyncSessionLocal() as db:
        failed = await db.execute(
            update(SrtJobMarket)
            .where(SrtJobMarket.status.in_(("queued", "translating")))
            .values(status="failed", error_message=_INTERRUPTED_MESSAGE, updated_at=now)
        )
        stopped = await db.execute(
            update(SrtJobMarket).where(SrtJobMarket.status == "stopping").values(status="idle", updated_at=now)
        )
        await db.commit()
        await _move_hidden_files(db)
        return failed.rowcount + stopped.rowcount


async def build_compare(
    db: AsyncSession, cloud_db: AsyncSession, job: SrtJob, *, market_code: str | None, all_markets: bool
) -> TaskSrtCompareResponse:
    """Same shape as the pipeline's compare view, so both use one window."""
    rows = await job_markets(db, job.id)
    markets = {m.id: with_machine_settings(m) for m in await _load_markets(cloud_db)}
    source = _read_cues(source_path(job))
    outputs = {row.market_code: _read_cues(translated_path(job, row.market_code)) for row in rows}

    items: list[AvailableTranslationItem] = []
    for row in rows:
        market = markets.get(row.market_id)
        items.append(
            AvailableTranslationItem(
                market_id=str(row.market_id),
                market_code=row.market_code,
                market_name=market.name if market else row.market_code,
                target_language=market.target_language if market else row.market_code,
                chars_per_second=float(market.chars_per_second) if market else 15.0,
                file_name=f"{Path(job.file_name).stem}.{row.market_code}.srt",
                has_translated_srt=bool(outputs[row.market_code]),
                translate_status="translating" if row.status == "stopping" else row.status,
                translate_progress_pct=row.progress_pct,
                error_message=row.error_message,
            )
        )
    wanted = (market_code or "").upper()
    active = next((i for i in items if i.market_code.upper() == wanted), None) or next(
        (i for i in items if i.has_translated_srt), items[0] if items else None
    )

    def pair(item: AvailableTranslationItem | None, position: int, seconds: float) -> CueMarketTranslation:
        lines = outputs[item.market_code] if item else []
        line = lines[position].text if position < len(lines) else ""
        limit = max(1, round((item.chars_per_second if item else 15.0) * seconds))
        return CueMarketTranslation(
            translated_text=line, translated_char_count=len(line), max_chars=limit, over_budget=len(line) > limit
        )

    cues: list[SrtCompareCueResponse] = []
    for position, cue in enumerate(source):
        seconds = _cue_duration_sec(cue)
        shown = pair(active, position, seconds)
        cues.append(
            SrtCompareCueResponse(
                index=cue.index,
                start=cue.start,
                end=cue.end,
                duration_sec=seconds,
                original_text=cue.text,
                **shown.model_dump(),
                translations_by_market={
                    i.market_code: pair(i, position, seconds) for i in items if i.has_translated_srt
                } if all_markets else {},
            )
        )
    return TaskSrtCompareResponse(
        task_id=job.id,
        file_name=job.file_name,
        srt_status="completed",
        translate_status=active.translate_status if active else "idle",
        translate_progress_pct=active.translate_progress_pct if active else 0,
        translate_error_message=active.error_message if active else None,
        has_original_srt=bool(source),
        has_translated_srt=bool(active and active.has_translated_srt),
        market_id=UUID(active.market_id) if active else None,
        market_code=active.market_code if active else None,
        market_name=active.market_name if active else None,
        target_language=active.target_language if active else None,
        chars_per_second=active.chars_per_second if active else 15.0,
        translation_model=config_module.settings.CLAUDE_TRANSLATION_MODEL,
        available_translations=items,
        cues=cues,
    )
