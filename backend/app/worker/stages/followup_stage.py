"""Step 1 follow-up: auto-chain Step 2 translation after the SRT is committed."""

from collections.abc import Callable
import logging
from uuid import UUID

from backend.app.core import config as config_module
from backend.app.models.transvoice import DubTask

# Logger name kept from the pre-split srt_stage module so log records are unchanged.
logger = logging.getLogger("backend.app.worker.stages.srt_stage")


async def schedule_auto_translate(
    *,
    task: DubTask,
    on_schedule_translate: Callable[[UUID, list[UUID], UUID], None] | None,
) -> None:
    """Schedule (or run inline) translation for every selected market when requested."""
    # Auto-chain Step 2 translation concurrently across all selected markets
    auto_market_ids: list = []
    for raw_mid in (task.target_market_ids or []):
        try:
            auto_market_ids.append(UUID(str(raw_mid)))
        except Exception:
            pass
    if not auto_market_ids and task.target_market_id is not None:
        auto_market_ids.append(task.target_market_id)

    if (
        "translate" in (task.pipeline_steps or [])
        and auto_market_ids
        and config_module.settings.ANTHROPIC_API_KEY
    ):
        try:
            from backend.app.modules.translation import srt_translator

            logger.info(
                "event=auto_chain_translate task_id=%s market_ids=%s",
                task.id,
                [str(m) for m in auto_market_ids],
            )
            if on_schedule_translate is not None:
                on_schedule_translate(task.id, auto_market_ids, task.user_id)
            else:
                await srt_translator.run_task_translations_for_markets(
                    task.id,
                    auto_market_ids,
                    actor_user_id=task.user_id,
                )
        except Exception as err:
            logger.warning(
                "event=auto_chain_translate_error task_id=%s error=%s",
                task.id,
                err,
            )
