"""Endpoints for films and their character tables."""

from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.film import Film
from backend.app.models.market import Market
from backend.app.models.profile import Profile
from backend.app.modules.translation import film_characters, film_files, srt_translator
from backend.app.schemas.film import (
    CharacterTableResponse,
    FilmRequest,
    FilmResponse,
    ImportedCharactersResponse,
    SaveCharactersRequest,
)
from backend.app.shared import market_access

router = APIRouter()

_NO_FILM = "Không tìm thấy phim này."


def _granted_market(market_id: UUID, profile: Profile = Depends(get_current_profile)) -> UUID:
    market_access.ensure_can_use(profile, [market_id])
    return market_id


async def _known_film(film_id: UUID, db: AsyncSession = Depends(get_local_db)) -> UUID:
    if await db.get(Film, film_id) is None:
        raise HTTPException(404, _NO_FILM)
    return film_id


async def _response(
    film_id: UUID, market_id: UUID, table: film_characters.Table, unsaved_files: list[str] | None = None
) -> CharacterTableResponse:
    return CharacterTableResponse(
        film_id=film_id,
        market_id=market_id,
        status=table.status,
        version=table.version,
        rows=table.rows,
        waiting_count=await srt_translator.count_waiting(film_id, market_id),
        unsaved_files=unsaved_files or [],
    )


@router.get("", response_model=list[FilmResponse])
async def list_films(
    _profile: Profile = Depends(get_current_profile), db: AsyncSession = Depends(get_local_db)
) -> list[Film]:
    """Films of this machine, by name."""
    return await film_characters.list_films(db)


@router.post("", response_model=FilmResponse)
async def create_film(
    payload: FilmRequest,
    _profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> Film:
    """Make a film, or return the one that already has this name."""
    return await film_characters.create_film(db, payload.name)


@router.patch("/{film_id}", response_model=FilmResponse)
async def rename_film(
    film_id: UUID,
    payload: FilmRequest,
    _profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> Film:
    try:
        film = await film_characters.rename_film(db, film_id, payload.name)
    except film_characters.FilmNameTaken as exc:
        raise HTTPException(409, "Đã có phim khác dùng tên này.") from exc
    if film is None:
        raise HTTPException(404, _NO_FILM)
    return film


@router.get("/{film_id}/characters/{market_id}", response_model=CharacterTableResponse)
async def get_characters(
    market_id: UUID = Depends(_granted_market), film_id: UUID = Depends(_known_film)
) -> CharacterTableResponse:
    table = await film_characters.load_table(film_id, market_id) or film_characters.Table()
    return await _response(film_id, market_id, table)


@router.put("/{film_id}/characters/{market_id}", response_model=CharacterTableResponse)
async def save_characters(
    payload: SaveCharactersRequest,
    market_id: UUID = Depends(_granted_market),
    film_id: UUID = Depends(_known_film),
    cloud_db: AsyncSession = Depends(get_db),
) -> CharacterTableResponse:
    """Save the whole table; with `approve`, start the episodes that wait for it."""
    market = await cloud_db.get(Market, market_id)
    if market is None:
        raise HTTPException(404, "Không tìm thấy thị trường này.")
    rows = [{**row.model_dump(), "isNew": False} for row in payload.rows]
    try:
        table = await film_characters.save_table(
            film_id, market_id, market.code, rows, payload.version, approve=payload.approve
        )
    except film_characters.TableChanged as exc:
        raise HTTPException(409, "Bảng vừa có thay đổi. Hãy tải lại.") from exc
    unsaved_files = await film_files.write_film_copies(film_id, market_id)
    response = await _response(film_id, market_id, table, unsaved_files)
    if table.status == "ready":
        srt_translator.resume_waiting(film_id, market_id)
    return response


@router.post(
    "/{film_id}/characters/{market_id}/import",
    response_model=ImportedCharactersResponse,
    dependencies=[Depends(_granted_market), Depends(_known_film)],
)
async def import_characters(file: UploadFile = File(...)) -> ImportedCharactersResponse:
    """Read a CSV copy for the screen. Nothing is saved until the user saves the table."""
    try:
        rows = film_files.parse_copy(await file.read(film_files.MAX_FILE_BYTES + 1))
    except film_files.CsvError as exc:
        raise HTTPException(422, str(exc)) from exc
    return ImportedCharactersResponse(rows=rows)
