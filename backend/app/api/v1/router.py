from fastapi import APIRouter

from backend.app.modules.system import machine_router as machine
from backend.app.modules.narration import router as narration
from backend.app.modules.render import router as render
from backend.app.modules.speakers import router as speakers
from backend.app.modules.storage import router as storage
from backend.app.modules.ocr import router as transvoice_ocr

from backend.app.modules.auth import router as auth
from backend.app.modules.drive import router as drive
from backend.app.modules.system import health_router as health
from backend.app.modules.pipeline import internal_router as internal
from backend.app.modules.markets import router as markets
from backend.app.modules.research import router as research
from backend.app.modules.pipeline import router as transvoice
from backend.app.modules.translation import films_router as films
from backend.app.modules.translation import srt_jobs_router as srt_jobs

api_router = APIRouter()
api_router.include_router(internal.router, prefix="/internal", tags=["Internal"])
api_router.include_router(speakers.router, tags=["TransVoice"])
api_router.include_router(narration.router, tags=["TransVoice"])
api_router.include_router(render.router, tags=["TransVoice"])
api_router.include_router(storage.router, tags=["Storage"])
api_router.include_router(machine.router, prefix="/machine", tags=["Machine"])
api_router.include_router(health.router, tags=["Health"])
api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(research.router, prefix="/research", tags=["Research"])
api_router.include_router(drive.router, prefix="/drive", tags=["Drive"])
api_router.include_router(transvoice_ocr.router, prefix="/transvoice", tags=["TransVoice"])
api_router.include_router(transvoice.router, prefix="/transvoice", tags=["TransVoice"])
api_router.include_router(markets.router, prefix="/markets", tags=["Markets"])
api_router.include_router(films.router, prefix="/films", tags=["Films"])
api_router.include_router(srt_jobs.router, prefix="/srt-jobs", tags=["SRT jobs"])
