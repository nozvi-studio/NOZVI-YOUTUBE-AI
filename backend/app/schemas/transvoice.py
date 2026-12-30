from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.core import config as config_module


DRIVE_ID_PATTERN = r"^[A-Za-z0-9_-]{10,128}$"
MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024 * 1024


def _max_upload_file_size_bytes() -> int:
    limit_gb = max(1, int(config_module.settings.MAX_UPLOAD_FILE_SIZE_GB))
    return limit_gb * 1024 * 1024 * 1024


def _validate_max_file_size(value: int) -> int:
    limit_bytes = _max_upload_file_size_bytes()
    if value > limit_bytes:
        limit_gb = max(1, int(config_module.settings.MAX_UPLOAD_FILE_SIZE_GB))
        raise ValueError(f"Dung lượng file vượt quá giới hạn tối đa {limit_gb} GB.")
    return value

OutputFolderMode = Literal["batch_root", "per_video"]
VideoSourceType = Literal["gdrive", "upload"]
PipelineStepKey = Literal["srt", "translate", "tts", "render"]
_PIPELINE_STEP_ORDER: tuple[PipelineStepKey, ...] = ("srt", "translate", "tts", "render")


def _normalize_market_ids(value: list[UUID | str] | None) -> list[UUID]:
    if not value:
        return []
    seen: set[UUID] = set()
    ordered: list[UUID] = []
    for item in value:
        if item is None:
            continue
        uid = item if isinstance(item, UUID) else UUID(str(item).strip())
        if uid not in seen:
            seen.add(uid)
            ordered.append(uid)
    return ordered


# waiting_names: the character table of the film waits for the user.
TranslationStatus = Literal[
    "idle", "queued", "translating", "waiting_names", "completed", "failed"
]


class MarketTranslationState(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    status: TranslationStatus = "idle"
    progress_pct: int = Field(
        default=0,
        serialization_alias="progressPct",
        validation_alias=AliasChoices("progressPct", "progress_pct"),
    )
    translated_srt_path: str | None = Field(
        default=None,
        serialization_alias="translatedSrtPath",
        validation_alias=AliasChoices("translatedSrtPath", "translated_srt_path"),
    )
    error_message: str | None = Field(
        default=None,
        serialization_alias="errorMessage",
        validation_alias=AliasChoices("errorMessage", "error_message"),
    )
    updated_at: str | None = Field(
        default=None,
        serialization_alias="updatedAt",
        validation_alias=AliasChoices("updatedAt", "updated_at"),
    )


def _normalize_pipeline_steps(value: list[str] | None) -> list[PipelineStepKey]:
    if not value:
        return ["srt"]
    allowed = set(_PIPELINE_STEP_ORDER)
    picked = {str(item).strip().lower() for item in value if str(item).strip()}
    invalid = picked - allowed
    if invalid:
        raise ValueError(f"Bước xử lý không hợp lệ: {', '.join(sorted(invalid))}")
    if "render" in picked or "tts" in picked:
        return ["srt", "translate", "tts", "render"]
    if "translate" in picked:
        return ["srt", "translate"]
    return ["srt"]
DubBatchStatus = Literal[
    "uploading",
    "queued",
    "processing",
    "completed",
    "partial_failed",
    "failed",
    "cancelled",
]
DubTaskStatus = Literal[
    "uploading",
    "queued",
    "downloading",
    "extracting",
    "transcribing",
    "uploading_output",
    "completed",
    "failed",
    "cancelled",
]


class OutputFolderSelectionMixin(BaseModel):
    """Optional output folder metadata (defaults to local per-video data/<video-name>/ folder)."""

    model_config = ConfigDict(populate_by_name=True)

    output_mode: OutputFolderMode = Field(
        default="per_video",
        validation_alias=AliasChoices("outputMode", "output_mode"),
        serialization_alias="outputMode",
    )
    default_output_folder_id: str | None = Field(
        default=None,
        max_length=255,
        validation_alias=AliasChoices("defaultOutputFolderId", "default_output_folder_id"),
        serialization_alias="defaultOutputFolderId",
    )
    default_output_folder_name: str | None = Field(
        default=None,
        max_length=512,
        validation_alias=AliasChoices("defaultOutputFolderName", "default_output_folder_name"),
        serialization_alias="defaultOutputFolderName",
    )
    default_output_folder_link: str | None = Field(
        default=None,
        max_length=1024,
        validation_alias=AliasChoices("defaultOutputFolderLink", "default_output_folder_link"),
        serialization_alias="defaultOutputFolderLink",
    )


class CreateDriveBatchFileInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    file_id: str = Field(
        pattern=DRIVE_ID_PATTERN,
        validation_alias=AliasChoices("fileId", "file_id"),
        serialization_alias="fileId",
    )
    file_name: str = Field(
        min_length=1,
        max_length=512,
        validation_alias=AliasChoices("fileName", "file_name"),
        serialization_alias="fileName",
    )
    file_size: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices("fileSize", "file_size"),
        serialization_alias="fileSize",
    )
    target_output_folder_id: str | None = Field(
        default=None,
        max_length=255,
        validation_alias=AliasChoices("targetOutputFolderId", "target_output_folder_id"),
        serialization_alias="targetOutputFolderId",
    )
    pipeline_steps: list[PipelineStepKey] = Field(
        default_factory=lambda: ["srt"],
        validation_alias=AliasChoices("pipelineSteps", "pipeline_steps"),
        serialization_alias="pipelineSteps",
    )
    target_market_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("targetMarketId", "target_market_id"),
        serialization_alias="targetMarketId",
    )
    target_market_ids: list[UUID] = Field(
        default_factory=list,
        validation_alias=AliasChoices("targetMarketIds", "target_market_ids"),
        serialization_alias="targetMarketIds",
    )
    film_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("filmId", "film_id"),
        serialization_alias="filmId",
    )
    ocr_config: dict[str, Any] | None = Field(
        default=None,
        validation_alias=AliasChoices("ocrConfig", "ocr_config"),
        serialization_alias="ocrConfig",
    )

    @field_validator("file_size")
    @classmethod
    def check_file_size(cls, value: int) -> int:
        return _validate_max_file_size(value)

    @field_validator("pipeline_steps", mode="before")
    @classmethod
    def check_pipeline_steps(cls, value: list[str] | None) -> list[PipelineStepKey]:
        return _normalize_pipeline_steps(value)

    @field_validator("target_market_ids", mode="before")
    @classmethod
    def check_target_market_ids(cls, value: list[UUID | str] | None) -> list[UUID]:
        return _normalize_market_ids(value)


class CreateDriveBatchRequest(OutputFolderSelectionMixin):
    files: list[CreateDriveBatchFileInput] = Field(min_length=1)


class InitUploadBatchFileInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    file_name: str = Field(
        min_length=1,
        max_length=512,
        validation_alias=AliasChoices("fileName", "file_name"),
        serialization_alias="fileName",
    )
    file_size: int = Field(
        gt=0,
        validation_alias=AliasChoices("fileSize", "file_size"),
        serialization_alias="fileSize",
    )
    target_output_folder_id: str | None = Field(
        default=None,
        max_length=255,
        validation_alias=AliasChoices("targetOutputFolderId", "target_output_folder_id"),
        serialization_alias="targetOutputFolderId",
    )
    pipeline_steps: list[PipelineStepKey] = Field(
        default_factory=lambda: ["srt"],
        validation_alias=AliasChoices("pipelineSteps", "pipeline_steps"),
        serialization_alias="pipelineSteps",
    )
    target_market_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("targetMarketId", "target_market_id"),
        serialization_alias="targetMarketId",
    )
    target_market_ids: list[UUID] = Field(
        default_factory=list,
        validation_alias=AliasChoices("targetMarketIds", "target_market_ids"),
        serialization_alias="targetMarketIds",
    )
    film_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("filmId", "film_id"),
        serialization_alias="filmId",
    )
    ocr_config: dict[str, Any] | None = Field(
        default=None,
        validation_alias=AliasChoices("ocrConfig", "ocr_config"),
        serialization_alias="ocrConfig",
    )

    @field_validator("file_size")
    @classmethod
    def check_file_size(cls, value: int) -> int:
        return _validate_max_file_size(value)

    @field_validator("pipeline_steps", mode="before")
    @classmethod
    def check_pipeline_steps(cls, value: list[str] | None) -> list[PipelineStepKey]:
        return _normalize_pipeline_steps(value)

    @field_validator("target_market_ids", mode="before")
    @classmethod
    def check_target_market_ids(cls, value: list[UUID | str] | None) -> list[UUID]:
        return _normalize_market_ids(value)


class InitUploadBatchRequest(OutputFolderSelectionMixin):
    files: list[InitUploadBatchFileInput] = Field(min_length=1)


class DubTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    batch_id: UUID = Field(
        serialization_alias="batchId",
        validation_alias=AliasChoices("batchId", "batch_id"),
    )
    file_name: str = Field(
        serialization_alias="fileName",
        validation_alias=AliasChoices("fileName", "file_name"),
    )
    file_size: int = Field(
        serialization_alias="fileSize",
        validation_alias=AliasChoices("fileSize", "file_size"),
    )
    duration: float | None = None
    asr_provider: str | None = Field(
        default=None,
        serialization_alias="asrProvider",
        validation_alias=AliasChoices("asrProvider", "asr_provider"),
    )
    srt_source_engine: str | None = Field(
        default=None,
        serialization_alias="srtSourceEngine",
        validation_alias=AliasChoices("srtSourceEngine", "srt_source_engine"),
    )
    render_overrides: dict[str, str] | None = Field(
        default=None,
        serialization_alias="renderOverrides",
        validation_alias=AliasChoices("renderOverrides", "render_overrides"),
    )
    ocr_config: dict[str, Any] | None = Field(
        default=None,
        serialization_alias="ocrConfig",
        validation_alias=AliasChoices("ocrConfig", "ocr_config"),
    )
    srt_quality: dict[str, Any] | None = Field(
        default=None,
        serialization_alias="srtQuality",
        validation_alias=AliasChoices("srtQuality", "srt_quality"),
    )
    source_type: VideoSourceType = Field(
        serialization_alias="sourceType",
        validation_alias=AliasChoices("sourceType", "source_type"),
    )
    source_drive_file_id: str | None = Field(
        default=None,
        serialization_alias="sourceDriveFileId",
        validation_alias=AliasChoices("sourceDriveFileId", "source_drive_file_id"),
    )
    target_output_folder_id: str = Field(
        serialization_alias="targetOutputFolderId",
        validation_alias=AliasChoices("targetOutputFolderId", "target_output_folder_id"),
    )
    create_video_subfolder: bool = Field(
        serialization_alias="createVideoSubfolder",
        validation_alias=AliasChoices("createVideoSubfolder", "create_video_subfolder"),
    )
    resolved_output_folder_id: str | None = Field(
        default=None,
        serialization_alias="resolvedOutputFolderId",
        validation_alias=AliasChoices("resolvedOutputFolderId", "resolved_output_folder_id"),
    )
    output_srt_drive_file_id: str | None = Field(
        default=None,
        serialization_alias="outputSrtDriveFileId",
        validation_alias=AliasChoices("outputSrtDriveFileId", "output_srt_drive_file_id"),
    )
    output_drive_web_link: str | None = Field(
        default=None,
        serialization_alias="outputDriveWebLink",
        validation_alias=AliasChoices("outputDriveWebLink", "output_drive_web_link"),
    )
    pipeline_steps: list[PipelineStepKey] = Field(
        default_factory=lambda: ["srt"],
        serialization_alias="pipelineSteps",
        validation_alias=AliasChoices("pipelineSteps", "pipeline_steps"),
    )
    target_market_id: UUID | None = Field(
        default=None,
        serialization_alias="targetMarketId",
        validation_alias=AliasChoices("targetMarketId", "target_market_id"),
    )
    target_market_ids: list[str] = Field(
        default_factory=list,
        serialization_alias="targetMarketIds",
        validation_alias=AliasChoices("targetMarketIds", "target_market_ids"),
    )
    film_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("filmId", "film_id"),
        serialization_alias="filmId",
    )
    market_translations: dict[str, MarketTranslationState] = Field(
        default_factory=dict,
        serialization_alias="marketTranslations",
        validation_alias=AliasChoices("marketTranslations", "market_translations"),
    )
    translate_status: TranslationStatus = (
        Field(
            default="idle",
            serialization_alias="translateStatus",
            validation_alias=AliasChoices("translateStatus", "translate_status"),
        )
    )
    translate_progress_pct: int = Field(
        default=0,
        serialization_alias="translateProgressPct",
        validation_alias=AliasChoices(
            "translateProgressPct", "translate_progress_pct"
        ),
    )
    translated_srt_path: str | None = Field(
        default=None,
        serialization_alias="translatedSrtPath",
        validation_alias=AliasChoices("translatedSrtPath", "translated_srt_path"),
    )
    translate_error_message: str | None = Field(
        default=None,
        serialization_alias="translateErrorMessage",
        validation_alias=AliasChoices(
            "translateErrorMessage", "translate_error_message"
        ),
    )

    @field_validator("translate_status", mode="before")
    @classmethod
    def check_response_translate_status(cls, value: str | None) -> str:
        if not value:
            return "idle"
        return value

    @field_validator("translate_progress_pct", mode="before")
    @classmethod
    def check_response_translate_progress(cls, value: int | None) -> int:
        if value is None:
            return 0
        return int(value)

    @field_validator("pipeline_steps", mode="before")
    @classmethod
    def check_response_pipeline_steps(
        cls, value: list[str] | None
    ) -> list[PipelineStepKey]:
        return _normalize_pipeline_steps(value)
    status: DubTaskStatus
    progress_pct: int = Field(
        serialization_alias="progressPct",
        validation_alias=AliasChoices("progressPct", "progress_pct"),
    )
    attempts: int
    max_attempts: int = Field(
        serialization_alias="maxAttempts",
        validation_alias=AliasChoices("maxAttempts", "max_attempts"),
    )
    error_code: str | None = Field(
        default=None,
        serialization_alias="errorCode",
        validation_alias=AliasChoices("errorCode", "error_code"),
    )
    error_message: str | None = Field(
        default=None,
        serialization_alias="errorMessage",
        validation_alias=AliasChoices("errorMessage", "error_message"),
    )
    created_at: datetime = Field(
        serialization_alias="createdAt",
        validation_alias=AliasChoices("createdAt", "created_at"),
    )
    updated_at: datetime = Field(
        serialization_alias="updatedAt",
        validation_alias=AliasChoices("updatedAt", "updated_at"),
    )


class DubBatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    total_files: int = Field(
        serialization_alias="totalFiles",
        validation_alias=AliasChoices("totalFiles", "total_files"),
    )
    output_mode: OutputFolderMode = Field(
        serialization_alias="outputMode",
        validation_alias=AliasChoices("outputMode", "output_mode"),
    )
    default_output_folder_id: str | None = Field(
        default=None,
        serialization_alias="defaultOutputFolderId",
        validation_alias=AliasChoices("defaultOutputFolderId", "default_output_folder_id"),
    )
    default_output_folder_name: str | None = Field(
        default=None,
        serialization_alias="defaultOutputFolderName",
        validation_alias=AliasChoices("defaultOutputFolderName", "default_output_folder_name"),
    )
    default_output_folder_link: str | None = Field(
        default=None,
        serialization_alias="defaultOutputFolderLink",
        validation_alias=AliasChoices("defaultOutputFolderLink", "default_output_folder_link"),
    )
    status: DubBatchStatus
    created_at: datetime = Field(
        serialization_alias="createdAt",
        validation_alias=AliasChoices("createdAt", "created_at"),
    )
    updated_at: datetime = Field(
        serialization_alias="updatedAt",
        validation_alias=AliasChoices("updatedAt", "updated_at"),
    )
    tasks: list[DubTaskResponse] = Field(default_factory=list)


class InitUploadBatchResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    batch: DubBatchResponse
    tus_endpoint: str = Field(
        default="/api/v1/transvoice/uploads",
        serialization_alias="tusEndpoint",
        validation_alias=AliasChoices("tusEndpoint", "tus_endpoint"),
    )


class RetryFailedBatchResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    batch_id: UUID = Field(
        serialization_alias="batchId",
        validation_alias=AliasChoices("batchId", "batch_id"),
    )
    retried_count: int = Field(
        serialization_alias="retriedCount",
        validation_alias=AliasChoices("retriedCount", "retried_count"),
    )
    tasks: list[DubTaskResponse] = Field(default_factory=list)


class UpdateTaskRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    file_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
        validation_alias=AliasChoices("fileName", "file_name"),
        serialization_alias="fileName",
    )
    pipeline_steps: list[PipelineStepKey] | None = Field(
        default=None,
        validation_alias=AliasChoices("pipelineSteps", "pipeline_steps"),
        serialization_alias="pipelineSteps",
    )
    target_market_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("targetMarketId", "target_market_id"),
        serialization_alias="targetMarketId",
    )
    target_market_ids: list[UUID] | None = Field(
        default=None,
        validation_alias=AliasChoices("targetMarketIds", "target_market_ids"),
        serialization_alias="targetMarketIds",
    )
    # Sent as null: the video leaves its film. Not sent: nothing changes.
    film_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("filmId", "film_id"),
        serialization_alias="filmId",
    )

    @field_validator("pipeline_steps", mode="before")
    @classmethod
    def check_pipeline_steps(
        cls, value: list[str] | None
    ) -> list[PipelineStepKey] | None:
        if value is None:
            return None
        return _normalize_pipeline_steps(value)

    @field_validator("target_market_ids", mode="before")
    @classmethod
    def check_update_target_market_ids(
        cls, value: list[UUID | str] | None
    ) -> list[UUID] | None:
        if value is None:
            return None
        return _normalize_market_ids(value)


class DeleteTaskResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    deleted: bool = True
    task_id: UUID = Field(
        serialization_alias="taskId",
        validation_alias=AliasChoices("taskId", "task_id"),
    )
    batch_id: UUID = Field(
        serialization_alias="batchId",
        validation_alias=AliasChoices("batchId", "batch_id"),
    )
    batch_deleted: bool = Field(
        default=False,
        serialization_alias="batchDeleted",
        validation_alias=AliasChoices("batchDeleted", "batch_deleted"),
    )


class VideoFile(BaseModel):
    """One file in a video's folder."""

    model_config = ConfigDict(populate_by_name=True)

    name: str
    kind: Literal["source", "srt", "translation", "narration", "render", "stem", "other"]
    market_code: str | None = Field(default=None, serialization_alias="marketCode")
    size_bytes: int = Field(serialization_alias="sizeBytes")


class VideoFilesResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    files: list[VideoFile]
    total_bytes: int = Field(serialization_alias="totalBytes")


class DeleteVideoFilesRequest(BaseModel):
    names: list[str] = Field(min_length=1, max_length=200)


class DeleteVideoFilesResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    deleted: list[str]
    failed: list[str]
    freed_bytes: int = Field(serialization_alias="freedBytes")
    task: DubTaskResponse


class TranslateTaskRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    market_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("marketId", "market_id"),
        serialization_alias="marketId",
    )
    market_ids: list[UUID] | None = Field(
        default=None,
        validation_alias=AliasChoices("marketIds", "market_ids"),
        serialization_alias="marketIds",
    )

    @field_validator("market_ids", mode="before")
    @classmethod
    def check_translate_market_ids(
        cls, value: list[UUID | str] | None
    ) -> list[UUID] | None:
        if value is None:
            return None
        return _normalize_market_ids(value)


class CueMarketTranslation(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    translated_text: str = Field(
        default="",
        serialization_alias="translatedText",
        validation_alias=AliasChoices("translatedText", "translated_text"),
    )
    translated_char_count: int = Field(
        default=0,
        serialization_alias="translatedCharCount",
        validation_alias=AliasChoices("translatedCharCount", "translated_char_count"),
    )
    max_chars: int = Field(
        default=1,
        serialization_alias="maxChars",
        validation_alias=AliasChoices("maxChars", "max_chars"),
    )
    over_budget: bool = Field(
        default=False,
        serialization_alias="overBudget",
        validation_alias=AliasChoices("overBudget", "over_budget"),
    )


class SrtCompareCueResponse(BaseModel):
    speakers: list[int] = Field(default_factory=list)
    speaker: int | None = None
    warnings: list[str] = Field(default_factory=list)
    model_config = ConfigDict(populate_by_name=True)

    index: int
    start: str
    end: str
    duration_sec: float = Field(
        serialization_alias="durationSec",
        validation_alias=AliasChoices("durationSec", "duration_sec"),
    )
    max_chars: int = Field(
        serialization_alias="maxChars",
        validation_alias=AliasChoices("maxChars", "max_chars"),
    )
    original_text: str = Field(
        serialization_alias="originalText",
        validation_alias=AliasChoices("originalText", "original_text"),
    )
    translated_text: str = Field(
        default="",
        serialization_alias="translatedText",
        validation_alias=AliasChoices("translatedText", "translated_text"),
    )
    translated_char_count: int = Field(
        default=0,
        serialization_alias="translatedCharCount",
        validation_alias=AliasChoices("translatedCharCount", "translated_char_count"),
    )
    over_budget: bool = Field(
        default=False,
        serialization_alias="overBudget",
        validation_alias=AliasChoices("overBudget", "over_budget"),
    )
    translations_by_market: dict[str, CueMarketTranslation] = Field(
        default_factory=dict,
        serialization_alias="translationsByMarket",
        validation_alias=AliasChoices("translationsByMarket", "translations_by_market"),
    )


class AvailableTranslationItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    market_id: str | None = Field(
        default=None,
        serialization_alias="marketId",
        validation_alias=AliasChoices("marketId", "market_id"),
    )
    market_code: str = Field(
        serialization_alias="marketCode",
        validation_alias=AliasChoices("marketCode", "market_code"),
    )
    market_name: str = Field(
        serialization_alias="marketName",
        validation_alias=AliasChoices("marketName", "market_name"),
    )
    target_language: str = Field(
        serialization_alias="targetLanguage",
        validation_alias=AliasChoices("targetLanguage", "target_language"),
    )
    chars_per_second: float = Field(
        default=15.0,
        serialization_alias="charsPerSecond",
        validation_alias=AliasChoices("charsPerSecond", "chars_per_second"),
    )
    file_name: str = Field(
        default="",
        serialization_alias="fileName",
        validation_alias=AliasChoices("fileName", "file_name"),
    )
    has_translated_srt: bool = Field(
        default=True,
        serialization_alias="hasTranslatedSrt",
        validation_alias=AliasChoices("hasTranslatedSrt", "has_translated_srt"),
    )
    translate_status: str = Field(
        default="completed",
        serialization_alias="translateStatus",
        validation_alias=AliasChoices("translateStatus", "translate_status"),
    )
    translate_progress_pct: int = Field(
        default=100,
        serialization_alias="translateProgressPct",
        validation_alias=AliasChoices("translateProgressPct", "translate_progress_pct"),
    )
    error_message: str | None = Field(
        default=None,
        serialization_alias="errorMessage",
        validation_alias=AliasChoices("errorMessage", "error_message"),
    )


class TaskSrtCompareResponse(BaseModel):
    speaker_count: int | None = Field(default=None, serialization_alias="speakerCount")
    model_config = ConfigDict(populate_by_name=True)

    task_id: UUID = Field(
        serialization_alias="taskId",
        validation_alias=AliasChoices("taskId", "task_id"),
    )
    file_name: str = Field(
        serialization_alias="fileName",
        validation_alias=AliasChoices("fileName", "file_name"),
    )
    srt_status: str = Field(
        serialization_alias="srtStatus",
        validation_alias=AliasChoices("srtStatus", "srt_status"),
    )
    translate_status: str = Field(
        serialization_alias="translateStatus",
        validation_alias=AliasChoices("translateStatus", "translate_status"),
    )
    translate_progress_pct: int = Field(
        serialization_alias="translateProgressPct",
        validation_alias=AliasChoices(
            "translateProgressPct", "translate_progress_pct"
        ),
    )
    translate_error_message: str | None = Field(
        default=None,
        serialization_alias="translateErrorMessage",
        validation_alias=AliasChoices(
            "translateErrorMessage", "translate_error_message"
        ),
    )
    has_original_srt: bool = Field(
        serialization_alias="hasOriginalSrt",
        validation_alias=AliasChoices("hasOriginalSrt", "has_original_srt"),
    )
    has_translated_srt: bool = Field(
        serialization_alias="hasTranslatedSrt",
        validation_alias=AliasChoices("hasTranslatedSrt", "has_translated_srt"),
    )
    market_id: UUID | None = Field(
        default=None,
        serialization_alias="marketId",
        validation_alias=AliasChoices("marketId", "market_id"),
    )
    market_code: str | None = Field(
        default=None,
        serialization_alias="marketCode",
        validation_alias=AliasChoices("marketCode", "market_code"),
    )
    market_name: str | None = Field(
        default=None,
        serialization_alias="marketName",
        validation_alias=AliasChoices("marketName", "market_name"),
    )
    target_language: str | None = Field(
        default=None,
        serialization_alias="targetLanguage",
        validation_alias=AliasChoices("targetLanguage", "target_language"),
    )
    chars_per_second: float = Field(
        default=15.0,
        serialization_alias="charsPerSecond",
        validation_alias=AliasChoices("charsPerSecond", "chars_per_second"),
    )
    translation_model: str = Field(
        serialization_alias="translationModel",
        validation_alias=AliasChoices("translationModel", "translation_model"),
    )
    available_translations: list[AvailableTranslationItem] = Field(
        default_factory=list,
        serialization_alias="availableTranslations",
        validation_alias=AliasChoices(
            "availableTranslations", "available_translations"
        ),
    )
    cues: list[SrtCompareCueResponse] = Field(default_factory=list)


class LocalDataFolderItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    folder_name: str = Field(serialization_alias="folderName")
    file_name: str = Field(serialization_alias="fileName")
    file_size: int = Field(serialization_alias="fileSize")
    has_source_video: bool = Field(serialization_alias="hasSourceVideo")
    has_original_srt: bool = Field(serialization_alias="hasOriginalSrt")
    translated_markets: list[str] = Field(
        default_factory=list, serialization_alias="translatedMarkets"
    )
    narration_markets: list[str] = Field(
        default_factory=list, serialization_alias="narrationMarkets"
    )
    rendered_markets: list[str] = Field(
        default_factory=list, serialization_alias="renderedMarkets"
    )
    modified_at: datetime | None = Field(default=None, serialization_alias="modifiedAt")


class LocalDataScanResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    scanned_at: datetime = Field(serialization_alias="scannedAt")
    total_folders: int = Field(serialization_alias="totalFolders")
    folders: list[LocalDataFolderItem] = Field(default_factory=list)
