"""Endpoints for translating SRT files that do not belong to a video."""

import asyncio
from collections.abc import Sequence
from datetime import timezone
from pathlib import Path, PureWindowsPath
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.market import Market
from backend.app.models.profile import Profile
from backend.app.models.srt_job import SrtJob, SrtJobMarket
from backend.app.modules.translation import srt_jobs
from backend.app.modules.translation.srt_upload import SrtUploadError, read_uploaded_srt
from backend.app.shared import market_access
from backend.app.schemas.srt_job import (
    RejectedSrtFile,
    SrtJobCreateResponse,
    SrtJobMarketResponse,
    SrtJobResponse,
    SrtJobTranslateRequest,
)
from backend.app.schemas.transvoice import TaskSrtCompareResponse

router = APIRouter()

MAX_FILES = 20
MAX_FILE_BYTES = 5 * 1024 * 1024


def _response(job: SrtJob, rows: Sequence[SrtJobMarket]) -> SrtJobResponse:
    created = job.created_at
    return SrtJobResponse(
        id=job.id,
        file_name=job.file_name,
        cue_count=job.cue_count,
        # SQLite gives the time back without its zone.
        created_at=created if created.tzinfo else created.replace(tzinfo=timezone.utc),
        markets=[
            SrtJobMarketResponse(
                market_id=row.market_id,
                market_code=row.market_code,
                status=row.status,
                progress_pct=row.progress_pct,
                error_message=row.error_message,
                has_output=srt_jobs.has_output(job, row.market_code),
                cost_usd=row.cost_usd,
            )
            for row in rows
        ],
    )


async def _get_job(db: AsyncSession, job_id: UUID) -> SrtJob:
    """Everyone signed in on this machine shares its jobs, like its videos."""
    job = await db.get(SrtJob, job_id)
    if job is None:
        raise HTTPException(404, "Không tìm thấy file SRT này.")
    return job


async def _active_markets(cloud_db: AsyncSession, market_ids: Sequence[UUID]) -> list[Market]:
    wanted = set(market_ids)
    found = [m for m in await srt_jobs._load_markets(cloud_db) if m.id in wanted and m.is_active]
    if not wanted or len(found) != len(wanted):
        raise HTTPException(422, "Thị trường đã chọn không còn hoạt động. Vui lòng chọn lại.")
    return found


@router.post("", response_model=SrtJobCreateResponse, status_code=201)
async def create_srt_jobs(
    files: list[UploadFile] = File(...),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> SrtJobCreateResponse:
    """Add SRT files to the list. Each one is translated once its markets are chosen."""
    if len(files) > MAX_FILES:
        raise HTTPException(422, f"Mỗi lượt chỉ gửi được tối đa {MAX_FILES} file.")

    jobs: list[SrtJobResponse] = []
    rejected: list[RejectedSrtFile] = []
    for file in files:
        # Browsers may send a path; both separators count, whatever this machine runs.
        name = PureWindowsPath(file.filename or "").name or "phu-de.srt"
        raw = await file.read(MAX_FILE_BYTES + 1)
        try:
            if not name.lower().endswith(".srt"):
                raise SrtUploadError("Chỉ nhận file .srt.")
            if len(raw) > MAX_FILE_BYTES:
                raise SrtUploadError("File lớn hơn 5 MB.")
            cues = await asyncio.to_thread(read_uploaded_srt, raw)
        except SrtUploadError as exc:
            rejected.append(RejectedSrtFile(file_name=name, reason=str(exc)))
            continue
        job = await srt_jobs.create_job(db, user_id=current_profile.id, file_name=name, cues=cues)
        srt_jobs.log_event(
            job, current_profile.id, "srt_job_added", f"Thêm file {name} ({len(cues)} câu).", cueCount=len(cues)
        )
        jobs.append(_response(job, []))
    return SrtJobCreateResponse(jobs=jobs, rejected=rejected)


@router.get("", response_model=list[SrtJobResponse])
async def list_srt_jobs(
    _profile: Profile = Depends(get_current_profile), db: AsyncSession = Depends(get_local_db)
) -> list[SrtJobResponse]:
    return [_response(job, rows) for job, rows in await srt_jobs.list_jobs(db)]


@router.get("/{job_id}/compare", response_model=TaskSrtCompareResponse)
async def compare_srt_job(
    job_id: UUID,
    market_code: str | None = Query(default=None, alias="marketCode"),
    all_markets: bool = Query(default=False, alias="allMarkets"),
    _profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
    cloud_db: AsyncSession = Depends(get_db),
) -> TaskSrtCompareResponse:
    job = await _get_job(db, job_id)
    return await srt_jobs.build_compare(db, cloud_db, job, market_code=market_code, all_markets=all_markets)


@router.get("/{job_id}/download")
async def download_srt_job(
    job_id: UUID,
    market_code: str | None = Query(default=None, alias="marketCode"),
    _profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> FileResponse:
    """The translated file of one market, or the original without `marketCode`."""
    job = await _get_job(db, job_id)
    path, name = srt_jobs.source_path(job), job.file_name
    if market_code is not None:
        codes = {row.market_code for row in await srt_jobs.job_markets(db, job.id)}
        if market_code not in codes:
            raise HTTPException(404, "File này chưa được dịch sang thị trường đã chọn.")
        path = srt_jobs.translated_path(job, market_code)
        name = f"{Path(job.file_name).stem}.{market_code}.srt"
    if not path.is_file():
        raise HTTPException(404, "Không tìm thấy file SRT trên máy.")
    return FileResponse(path, filename=name, media_type="application/x-subrip; charset=utf-8")


@router.post("/{job_id}/translate", response_model=SrtJobResponse, status_code=202)
async def translate_srt_job(
    job_id: UUID,
    payload: SrtJobTranslateRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
    cloud_db: AsyncSession = Depends(get_db),
) -> SrtJobResponse:
    """Translate to the given markets, again if needed; ones still running are left alone."""
    job = await _get_job(db, job_id)
    market_access.ensure_can_use(current_profile, payload.market_ids)
    markets = await _active_markets(cloud_db, payload.market_ids)
    queued = await srt_jobs.queue_markets(db, job, markets)
    srt_jobs.start_markets(job.id, queued, actor_user_id=current_profile.id)
    return _response(job, await srt_jobs.job_markets(db, job.id))


@router.post("/{job_id}/cancel", response_model=SrtJobResponse)
async def cancel_srt_job(
    job_id: UUID, current_profile: Profile = Depends(get_current_profile), db: AsyncSession = Depends(get_local_db)
) -> SrtJobResponse:
    job = await _get_job(db, job_id)
    if await srt_jobs.cancel(db, job):
        srt_jobs.log_event(job, current_profile.id, "srt_job_stopped", f"Dừng dịch file {job.file_name}.", level="warning")
    return _response(job, await srt_jobs.job_markets(db, job.id))


@router.delete("/{job_id}", status_code=204)
async def delete_srt_job(
    job_id: UUID, current_profile: Profile = Depends(get_current_profile), db: AsyncSession = Depends(get_local_db)
) -> None:
    job = await _get_job(db, job_id)
    try:
        await srt_jobs.delete(db, job)
    except srt_jobs.SrtJobBusyError:
        raise HTTPException(409, "File đang được dịch. Vui lòng dừng rồi xóa lại.") from None
    except srt_jobs.SrtFileInUseError as exc:
        raise HTTPException(409, str(exc)) from None
    srt_jobs.log_event(job, current_profile.id, "srt_job_deleted", f"Xóa file {job.file_name} cùng các bản dịch.")
