from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

RenderJobState = Literal["queued", "separating", "mixing", "ready", "failed"]
SubtitleMaskMode = Literal["blur", "box", "none", "inpaint"]
InpaintFallbackMode = Literal["blur", "box"]
AspectPreset = Literal["original", "16:9", "9:16", "4:3", "3:4", "1:1", "4:5", "21:9"]
AspectFit = Literal["pad", "crop", "blur_bg"]
SeparationMode = Literal["fast_2stem", "cinematic_3stem"]


class RenderSubtitleConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    enabled: bool = True
    mask_mode: SubtitleMaskMode = Field(
        default="blur",
        validation_alias=AliasChoices("maskMode", "mask_mode"),
        serialization_alias="maskMode",
    )
    margin_bottom_pct: float = Field(
        default=6.0,
        ge=0.0,
        le=40.0,
        validation_alias=AliasChoices("marginBottomPct", "margin_bottom_pct"),
        serialization_alias="marginBottomPct",
    )
    mask_height_pct: float = Field(
        default=14.0,
        ge=4.0,
        le=35.0,
        validation_alias=AliasChoices("maskHeightPct", "mask_height_pct"),
        serialization_alias="maskHeightPct",
    )
    blur_strength: int = Field(
        default=14,
        ge=2,
        le=30,
        validation_alias=AliasChoices("blurStrength", "blur_strength"),
        serialization_alias="blurStrength",
    )
    font_size: int = Field(
        default=0,
        ge=0,
        le=120,
        validation_alias=AliasChoices("fontSize", "font_size"),
        serialization_alias="fontSize",
    )
    font_name: str | None = Field(
        default=None,
        max_length=80,
        validation_alias=AliasChoices("fontName", "font_name"),
        serialization_alias="fontName",
    )

    @field_validator("font_name", mode="before")
    @classmethod
    def _clean_font_name(cls, value: object) -> str | None:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None
    video_speed: float = Field(
        default=1.0,
        ge=0.95,
        le=1.10,
        validation_alias=AliasChoices("videoSpeed", "video_speed"),
        serialization_alias="videoSpeed",
    )
    aspect_preset: AspectPreset = Field(
        default="original",
        validation_alias=AliasChoices("aspectPreset", "aspect_preset"),
        serialization_alias="aspectPreset",
    )
    aspect_fit: AspectFit = Field(
        default="pad",
        validation_alias=AliasChoices("aspectFit", "aspect_fit"),
        serialization_alias="aspectFit",
    )
    inpaint_fallback: InpaintFallbackMode = Field(
        default="blur",
        validation_alias=AliasChoices("inpaintFallback", "inpaint_fallback"),
        serialization_alias="inpaintFallback",
    )
    original_dialogue_gain_db: float | None = Field(
        default=None,
        ge=-40.0,
        le=0.0,
        validation_alias=AliasChoices("originalDialogueGainDb", "original_dialogue_gain_db"),
        serialization_alias="originalDialogueGainDb",
    )
    deep_clean: bool = Field(
        default=False,
        validation_alias=AliasChoices("deepClean", "deep_clean"),
        serialization_alias="deepClean",
    )
    separation_mode: SeparationMode = Field(
        default="fast_2stem",
        validation_alias=AliasChoices("separationMode", "separation_mode"),
        serialization_alias="separationMode",
    )
    voice_gain: float = Field(
        default=1.0,
        ge=0.0,
        le=2.0,
        validation_alias=AliasChoices("voiceGain", "voice_gain"),
        serialization_alias="voiceGain",
    )
    music_gain: float = Field(
        default=0.75,
        ge=0.0,
        le=2.0,
        validation_alias=AliasChoices("musicGain", "music_gain"),
        serialization_alias="musicGain",
    )
    music_duck_gain: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Music level while the dubbed voice speaks; null keeps the music constant.",
        validation_alias=AliasChoices("musicDuckGain", "music_duck_gain"),
        serialization_alias="musicDuckGain",
    )
    sfx_gain: float = Field(
        default=0.85,
        ge=0.0,
        le=2.0,
        validation_alias=AliasChoices("sfxGain", "sfx_gain"),
        serialization_alias="sfxGain",
    )


class StartRenderRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    subtitle_config: RenderSubtitleConfig | None = Field(
        default=None,
        validation_alias=AliasChoices("subtitleConfig", "subtitle_config"),
        serialization_alias="subtitleConfig",
    )


class RenderPreviewRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    start_sec: float = Field(
        default=0.0,
        ge=0.0,
        le=86400.0,
        validation_alias=AliasChoices("startSec", "start_sec"),
        serialization_alias="startSec",
    )
    duration_sec: float = Field(
        default=10.0,
        ge=2.0,
        le=15.0,
        validation_alias=AliasChoices("durationSec", "duration_sec"),
        serialization_alias="durationSec",
    )
    format: Literal["mp4", "png"] = "mp4"
    subtitle_config: RenderSubtitleConfig | None = Field(
        default=None,
        validation_alias=AliasChoices("subtitleConfig", "subtitle_config"),
        serialization_alias="subtitleConfig",
    )
    task_overrides: "TaskRenderOverrides | None" = Field(
        default=None,
        validation_alias=AliasChoices("taskOverrides", "task_overrides"),
        serialization_alias="taskOverrides",
        description="Unsaved per-video overrides to preview; omit to use the saved ones.",
    )


class RenderJobSummary(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    task_id: UUID = Field(serialization_alias="taskId")
    market_id: UUID = Field(serialization_alias="marketId")
    state: RenderJobState
    progress_pct: int = Field(default=0, serialization_alias="progressPct")
    stage: str | None = None
    output_path: str | None = Field(default=None, serialization_alias="outputPath")
    file_size: int | None = Field(default=None, serialization_alias="fileSize")
    message: str | None = None
    has_instrumental: bool = Field(default=False, serialization_alias="hasInstrumental")
    subtitle_config: RenderSubtitleConfig | None = Field(
        default=None,
        serialization_alias="subtitleConfig",
    )
    task_overrides: "TaskRenderOverrides | None" = Field(
        default=None,
        serialization_alias="taskOverrides",
    )
    effective_subtitle_config: RenderSubtitleConfig | None = Field(
        default=None,
        serialization_alias="effectiveSubtitleConfig",
    )
    updated_at: datetime | None = Field(default=None, serialization_alias="updatedAt")


class RenderJobsMapResponse(BaseModel):
    jobs: dict[str, RenderJobSummary]


class TaskRenderOverrides(BaseModel):
    """Per-video render overrides; a field left null uses the global/batch render config."""

    model_config = ConfigDict(populate_by_name=True)

    aspect_preset: AspectPreset | None = Field(
        default=None,
        validation_alias=AliasChoices("aspectPreset", "aspect_preset"),
        serialization_alias="aspectPreset",
    )
    aspect_fit: AspectFit | None = Field(
        default=None,
        validation_alias=AliasChoices("aspectFit", "aspect_fit"),
        serialization_alias="aspectFit",
    )
    mask_mode: SubtitleMaskMode | None = Field(
        default=None,
        validation_alias=AliasChoices("maskMode", "mask_mode"),
        serialization_alias="maskMode",
    )
    separation_mode: SeparationMode | None = Field(
        default=None,
        validation_alias=AliasChoices("separationMode", "separation_mode"),
        serialization_alias="separationMode",
    )

    def to_storage(self) -> dict[str, str] | None:
        data = self.model_dump(by_alias=True, exclude_none=True)
        return data or None


class TaskRenderOverridesResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    task_id: UUID = Field(serialization_alias="taskId")
    overrides: TaskRenderOverrides
    has_overrides: bool = Field(serialization_alias="hasOverrides")


RenderPreviewRequest.model_rebuild()
RenderJobSummary.model_rebuild()
