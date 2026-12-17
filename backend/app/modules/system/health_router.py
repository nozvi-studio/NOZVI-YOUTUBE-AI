from datetime import datetime, timezone
from fastapi import APIRouter

from backend.app.core.database import check_database_connection

router = APIRouter()


@router.get("/health", summary="Health Check")
async def health_check() -> dict:
    """Return health status and database connectivity."""
    db_connected = await check_database_connection()
    return {
        "status": "ok",
        "service": "NOZVI Studio API",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "database": "connected" if db_connected else "disconnected",
    }
