"""Render source planning: AI inpaint vs. mask fallback and original dialogue source."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path

from backend.app.models.transvoice import DubTask
from backend.app.modules.render import audio_separator_3stem
from backend.app.modules.render import video_inpaint
from backend.app.modules.render.render_config import dialogue_gain_linear
from backend.app.modules.render.render_probe import probe_has_audio_stream

logger = logging.getLogger(__name__)


@dataclass
class RenderSourcePlan:
    """Resolved inputs for one render/preview: video input, effective config, dialogue source."""

    video_path: Path
    config: dict[str, object]
    mask_status: str = "not_requested"  # applied | cached | fallback:<code> | not_requested
    dialogue_path: Path | None = None
    dialogue_from_residual: bool = False

    @property
    def dialogue_source(self) -> str:
        if self.dialogue_path is not None:
            return "stem"
        return "residual" if self.dialogue_from_residual else "off"


async def resolve_inpaint_plan(
    task: DubTask,
    cfg: dict[str, object],
    video_path: Path,
    *,
    source_width: int,
    source_height: int,
    burn_subtitles: bool,
    allow_create: bool,
) -> RenderSourcePlan:
    """Turn `maskMode=inpaint` into a clean input video, or into its blur/box fallback."""
    if str(cfg["maskMode"]) != "inpaint" or not burn_subtitles:
        return RenderSourcePlan(video_path=video_path, config=cfg)
    fallback_cfg = {**cfg, "maskMode": str(cfg.get("inpaintFallback") or "blur")}
    rect = video_inpaint.compute_mask_rect(
        source_width,
        source_height,
        margin_bottom_pct=float(cfg["marginBottomPct"]),
        mask_height_pct=float(cfg["maskHeightPct"]),
    )
    folder = task.resolved_output_folder_id
    cached = video_inpaint.resolve_inpaint_cache_path(task.file_name, folder, rect)
    if video_inpaint.has_cached_inpaint(cached):
        return RenderSourcePlan(video_path=cached, config={**cfg, "maskMode": "none"}, mask_status="cached")
    if not allow_create:
        return RenderSourcePlan(video_path=video_path, config=fallback_cfg, mask_status="fallback:not_cached")
    if not video_inpaint.is_inpaint_configured():
        return RenderSourcePlan(video_path=video_path, config=fallback_cfg, mask_status="fallback:not_configured")
    try:
        clean = await video_inpaint.ensure_inpainted_video(video_path, task.file_name, folder, rect)
    except video_inpaint.InpaintError as exc:
        logger.warning("Inpainting unavailable for task=%s (%s): %s", task.id, exc.code, exc)
        return RenderSourcePlan(video_path=video_path, config=fallback_cfg, mask_status=f"fallback:{exc.code}")
    return RenderSourcePlan(video_path=clean, config={**cfg, "maskMode": "none"}, mask_status="applied")


async def resolve_dialogue_plan(
    plan: RenderSourcePlan,
    three_stems: "audio_separator_3stem.ThreeStemPaths | None",
    *,
    has_background_stem: bool,
) -> RenderSourcePlan:
    """Pick the original dialogue source for `originalDialogueGainDb` (stem first, then residual)."""
    if dialogue_gain_linear(plan.config.get("originalDialogueGainDb")) is None or not has_background_stem:
        return plan
    if three_stems is not None and audio_separator_3stem.has_dialogue_stem(three_stems):
        plan.dialogue_path = three_stems.dialogue_path
    elif await probe_has_audio_stream(plan.video_path):
        plan.dialogue_from_residual = True
    return plan


def mask_fallback_message(mask_status: str) -> str | None:
    if not mask_status.startswith("fallback:"):
        return None
    reasons = {
        "insufficient_vram": "GPU không đủ VRAM",
        "not_configured": "chưa cấu hình máy chủ xóa phụ đề",
        "unreachable": "không kết nối được máy chủ xóa phụ đề",
        "engine_unavailable": "máy chủ chưa cài mô hình xóa phụ đề",
        "not_cached": "chưa có bản xóa phụ đề, bản xem nhanh dùng chế độ dự phòng",
    }
    code = mask_status.split(":", 1)[1]
    reason = reasons.get(code, "xóa phụ đề bằng AI gặp lỗi")
    return f"Không xóa được phụ đề gốc bằng AI ({reason}), đã dùng chế độ che dự phòng."
