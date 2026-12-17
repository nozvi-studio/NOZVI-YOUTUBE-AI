"""TransVoice HTTP API (mounted at /transvoice).

Routes live in per-resource sub-routers; they are included here in the original
registration order, which FastAPI uses for matching.
"""

from fastapi import APIRouter

from backend.app.shared import media_processor
from backend.app.modules.pipeline import batches_router
from backend.app.modules.pipeline import events_router
from backend.app.modules.pipeline import monitoring_router
from backend.app.modules.pipeline import srt_router
from backend.app.modules.pipeline import tasks_router
from backend.app.modules.pipeline import tus_uploads

router = APIRouter()

router.include_router(batches_router.router)
router.include_router(tasks_router.router)
router.include_router(srt_router.router)
router.include_router(events_router.router)
router.include_router(monitoring_router.router)
router.include_router(tus_uploads.create_phase3_tus_router())
