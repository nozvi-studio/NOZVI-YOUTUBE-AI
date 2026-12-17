import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.models.worker_machine import WorkerMachine
from backend.app.modules.render.render_encoders import normalize_video_encoder

router = APIRouter()
ACTIVE = {"queued", "running", "cancelling"}


class RenderConfigRequest(BaseModel):
    encoder: str | None = None


def online(machine):
    return bool(machine and machine.last_seen and
                datetime.now(timezone.utc) - machine.last_seen < timedelta(seconds=45))


@router.get("")
async def status(profile: Profile = Depends(get_current_profile), db: AsyncSession = Depends(get_db)):
    machine = await db.get(WorkerMachine, profile.id)
    return {
        "name": machine.name if machine else None,
        "online": online(machine),
        "pairing": bool(machine and machine.pairing_until and machine.pairing_until > datetime.now(timezone.utc)),
        "status": machine.status if machine else "idle",
        "renderEncoder": machine.render_encoder if machine else None,
        "result": machine.result if machine else None,
    }


@router.post("/pair")
async def issue_code(profile: Profile = Depends(get_current_profile), db: AsyncSession = Depends(get_db)):
    code = secrets.token_hex(10)
    values = dict(pairing_hash=hashlib.sha256(code.encode()).hexdigest(),
                  pairing_until=datetime.now(timezone.utc) + timedelta(minutes=10))
    stmt = insert(WorkerMachine).values(user_id=profile.id, **values)
    await db.execute(stmt.on_conflict_do_update(index_elements=["user_id"], set_=values))
    await db.commit()
    return {"code": code}


@router.post("/start")
async def start(profile: Profile = Depends(get_current_profile), db: AsyncSession = Depends(get_db)):
    machine = await db.get(WorkerMachine, profile.id, with_for_update=True)
    if not online(machine):
        raise HTTPException(409, "Máy chưa kết nối.")
    if machine.status in ACTIVE:
        raise HTTPException(409, "Máy đã có bài kiểm tra đang chờ hoặc đang chạy.")
    machine.run_id, machine.status, machine.result = uuid4(), "queued", None
    await db.commit()
    return {"status": "queued"}


@router.post("/cancel")
async def cancel(profile: Profile = Depends(get_current_profile), db: AsyncSession = Depends(get_db)):
    machine = await db.get(WorkerMachine, profile.id, with_for_update=True)
    if machine and machine.status in ACTIVE:
        machine.status = "cancelled" if machine.status == "queued" else "cancelling"
        await db.commit()
    return {"status": machine.status if machine else "idle"}


@router.patch("/render-config")
async def update_render_config(
    payload: RenderConfigRequest,
    profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
):
    machine = await db.get(WorkerMachine, profile.id, with_for_update=True)
    if machine is None:
        raise HTTPException(404, "Chưa có thông tin máy cho tài khoản này.")
    raw = (payload.encoder or "").strip().lower()
    if not raw or raw == "auto":
        machine.render_encoder = "auto"
    else:
        normalized = normalize_video_encoder(raw)
        if normalized is None:
            raise HTTPException(422, "Bộ mã hóa video không hợp lệ.")
        machine.render_encoder = normalized
    await db.commit()
    return {"renderEncoder": machine.render_encoder}
