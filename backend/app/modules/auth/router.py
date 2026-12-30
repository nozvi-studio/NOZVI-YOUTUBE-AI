from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.modules.auth import activity
from backend.app.schemas.profile import UserProfileResponse
from backend.app.shared import machine_settings
from backend.app.shared.hardware_policy import (
    HardwareMode,
    ProcessPriority,
    resolve_hardware_limits,
)

router = APIRouter()


@router.get(
    "/me",
    response_model=UserProfileResponse,
    summary="Get Current User Profile",
)
async def get_me(
    current_profile: Profile = Depends(get_current_profile),
) -> UserProfileResponse:
    """Return authenticated active user profile from public.profiles."""
    return UserProfileResponse.model_validate(current_profile)


class ActivityReport(BaseModel):
    event: activity.ActivityEvent


@router.post("/me/activity", status_code=204)
async def report_activity(
    report: ActivityReport,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> None:
    await activity.record(db, current_profile, report.event)


class AsrPreference(BaseModel):
    provider: Literal["faster_whisper", "groq", "hardsub_ocr", "hybrid_ocr"]


class AsrSettings(AsrPreference):
    groqAvailable: bool
    ocrAvailable: bool = False


@router.get("/me/asr")
async def get_asr_settings(current_profile: Profile = Depends(get_current_profile)) -> AsrSettings:
    from backend.app.modules.ocr import ocr_hardsub

    ocr_available = ocr_hardsub.is_ocr_available()
    provider = current_profile.asr_provider or settings.ASR_PROVIDER
    if (
        current_profile.asr_provider is None
        and provider in {"hardsub_ocr", "hybrid_ocr"}
        and not ocr_available
    ):
        provider = "faster_whisper"
    return AsrSettings(
        provider=provider,
        groqAvailable=bool(settings.GROQ_API_KEY),
        ocrAvailable=ocr_available,
    )


@router.put("/me/asr")
async def update_asr_settings(
    preference: AsrPreference,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> AsrSettings:
    from backend.app.modules.ocr import ocr_hardsub

    if preference.provider == "groq" and not settings.GROQ_API_KEY:
        raise HTTPException(status_code=409, detail="Groq chưa được cấu hình.")
    if preference.provider in {"hardsub_ocr", "hybrid_ocr"} and not ocr_hardsub.is_ocr_available():
        raise HTTPException(
            status_code=409,
            detail="Máy chủ chưa cài đặt thành phần đọc phụ đề trên hình.",
        )
    current_profile.asr_provider = preference.provider
    await db.commit()
    return await get_asr_settings(current_profile)


class HardwarePreference(BaseModel):
    mode: HardwareMode


class HardwareEffectiveLimits(BaseModel):
    maxConcurrentMediaJobs: int
    maxConcurrentRenderJobs: int
    workerProcesses: int
    ffmpegThreads: int
    whisperCpuThreads: int
    asrChunkConcurrency: int
    diarizationThreads: int
    processPriority: ProcessPriority
    gpuRestPercent: int
    omnivoiceBatchSize: int
    gpuBatchesInFlight: int


class HardwareSettingsResponse(BaseModel):
    mode: HardwareMode
    cpuCores: int
    ramGiB: float
    effectiveLimits: HardwareEffectiveLimits


def _build_hardware_response(mode: str | None) -> HardwareSettingsResponse:
    limits = resolve_hardware_limits(mode)
    return HardwareSettingsResponse(
        mode=limits.mode,
        cpuCores=limits.cpu_cores,
        ramGiB=limits.ram_gib,
        effectiveLimits=HardwareEffectiveLimits(
            maxConcurrentMediaJobs=limits.max_concurrent_media_jobs,
            maxConcurrentRenderJobs=limits.max_concurrent_render_jobs,
            workerProcesses=limits.worker_processes,
            ffmpegThreads=limits.ffmpeg_threads,
            whisperCpuThreads=limits.whisper_cpu_threads,
            asrChunkConcurrency=limits.asr_chunk_concurrency,
            diarizationThreads=limits.diarization_threads,
            processPriority=limits.process_priority,
            gpuRestPercent=round(100 * limits.gpu_rest_ratio / (1 + limits.gpu_rest_ratio)),
            omnivoiceBatchSize=limits.omnivoice_batch_size,
            gpuBatchesInFlight=limits.gpu_batches_in_flight,
        ),
    )


@router.get("/me/hardware")
async def get_hardware_settings(
    current_profile: Profile = Depends(get_current_profile),
) -> HardwareSettingsResponse:
    # The mode belongs to this machine (machine_settings), not to the shared profile row.
    return _build_hardware_response(machine_settings.load_hardware_mode())


@router.put("/me/hardware")
async def update_hardware_settings(
    preference: HardwarePreference,
    current_profile: Profile = Depends(get_current_profile),
) -> HardwareSettingsResponse:
    return _build_hardware_response(machine_settings.save_hardware_mode(preference.mode))
