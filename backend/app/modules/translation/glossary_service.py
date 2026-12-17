"""Structured translation glossary: CRUD with owner scoping and prompt injection for Step 2.

Scope rules:
- A term with `market_id IS NULL` is global for its owner (applies to all of that owner's markets).
- A market-scoped term overrides a global term with the same case-folded source term.
- Translation uses the glossary of the market owner (`Market.user_id`).
"""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Iterable, Sequence
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.models.market import Market, TranslationGlossaryTerm
from backend.app.schemas.market import (
    CreateGlossaryTermRequest,
    DeleteGlossaryTermResponse,
    GlossaryTermResponse,
    UpdateGlossaryTermRequest,
)

GlossaryScope = str  # "all" | "global" | "market"


def _serialize(term: TranslationGlossaryTerm) -> GlossaryTermResponse:
    return GlossaryTermResponse.model_validate(term)


async def _ensure_market_access(
    db: AsyncSession,
    user_id: UUID,
    market_id: UUID,
    *,
    is_admin: bool,
) -> Market:
    stmt = select(Market).where(Market.id == market_id)
    if not is_admin:
        stmt = stmt.where(Market.user_id == user_id)
    market = (await db.execute(stmt)).scalar_one_or_none()
    if market is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy thị trường này.")
    return market


async def _get_owned_term(
    db: AsyncSession,
    user_id: UUID,
    term_id: UUID,
    *,
    is_admin: bool,
) -> TranslationGlossaryTerm:
    stmt = select(TranslationGlossaryTerm).where(TranslationGlossaryTerm.id == term_id)
    if not is_admin:
        stmt = stmt.where(TranslationGlossaryTerm.user_id == user_id)
    term = (await db.execute(stmt)).scalar_one_or_none()
    if term is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy thuật ngữ này.")
    return term


async def _ensure_unique(
    db: AsyncSession,
    *,
    owner_id: UUID,
    market_id: UUID | None,
    source_term: str,
    exclude_id: UUID | None = None,
) -> None:
    stmt = select(TranslationGlossaryTerm.id).where(
        TranslationGlossaryTerm.user_id == owner_id,
        func.lower(TranslationGlossaryTerm.source_term) == source_term.lower(),
    )
    stmt = stmt.where(
        TranslationGlossaryTerm.market_id.is_(None)
        if market_id is None
        else TranslationGlossaryTerm.market_id == market_id
    )
    if exclude_id is not None:
        stmt = stmt.where(TranslationGlossaryTerm.id != exclude_id)
    if (await db.execute(stmt)).first() is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Thuật ngữ '{source_term}' đã có trong bảng thuật ngữ này.",
        )


async def list_terms(
    db: AsyncSession,
    user_id: UUID,
    *,
    is_admin: bool = False,
    market_id: UUID | None = None,
    scope: GlossaryScope = "all",
    search: str | None = None,
) -> list[GlossaryTermResponse]:
    """List terms. With `market_id` and scope "all", returns global + that market's terms."""
    stmt = select(TranslationGlossaryTerm)
    owner_id = user_id
    if market_id is not None:
        market = await _ensure_market_access(db, user_id, market_id, is_admin=is_admin)
        owner_id = market.user_id
    stmt = stmt.where(TranslationGlossaryTerm.user_id == owner_id)

    if scope == "global":
        stmt = stmt.where(TranslationGlossaryTerm.market_id.is_(None))
    elif scope == "market":
        if market_id is None:
            stmt = stmt.where(TranslationGlossaryTerm.market_id.is_not(None))
        else:
            stmt = stmt.where(TranslationGlossaryTerm.market_id == market_id)
    elif market_id is not None:
        stmt = stmt.where(
            or_(
                TranslationGlossaryTerm.market_id.is_(None),
                TranslationGlossaryTerm.market_id == market_id,
            )
        )

    if search and search.strip():
        pattern = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(TranslationGlossaryTerm.source_term).like(pattern),
                func.lower(TranslationGlossaryTerm.target_term).like(pattern),
            )
        )
    stmt = stmt.order_by(func.lower(TranslationGlossaryTerm.source_term))
    rows = (await db.execute(stmt)).scalars().all()
    return [_serialize(row) for row in rows]


async def create_term(
    db: AsyncSession,
    user_id: UUID,
    payload: CreateGlossaryTermRequest,
    *,
    is_admin: bool = False,
) -> GlossaryTermResponse:
    owner_id = user_id
    if payload.market_id is not None:
        market = await _ensure_market_access(db, user_id, payload.market_id, is_admin=is_admin)
        owner_id = market.user_id
    await _ensure_unique(
        db,
        owner_id=owner_id,
        market_id=payload.market_id,
        source_term=payload.source_term,
    )
    now = datetime.now(timezone.utc)
    term = TranslationGlossaryTerm(
        user_id=owner_id,
        market_id=payload.market_id,
        source_term=payload.source_term,
        target_term=payload.target_term,
        note=payload.note,
        case_sensitive=payload.case_sensitive,
        is_active=payload.is_active,
        created_at=now,
        updated_at=now,
    )
    db.add(term)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Thuật ngữ '{payload.source_term}' đã có trong bảng thuật ngữ này.",
        ) from exc
    await db.refresh(term)
    return _serialize(term)


async def update_term(
    db: AsyncSession,
    user_id: UUID,
    term_id: UUID,
    payload: UpdateGlossaryTermRequest,
    *,
    is_admin: bool = False,
) -> GlossaryTermResponse:
    term = await _get_owned_term(db, user_id, term_id, is_admin=is_admin)
    if payload.source_term is not None and payload.source_term != term.source_term:
        await _ensure_unique(
            db,
            owner_id=term.user_id,
            market_id=term.market_id,
            source_term=payload.source_term,
            exclude_id=term.id,
        )
        term.source_term = payload.source_term
    if payload.target_term is not None:
        term.target_term = payload.target_term
    if payload.note is not None:
        term.note = payload.note.strip()
    if payload.case_sensitive is not None:
        term.case_sensitive = payload.case_sensitive
    if payload.is_active is not None:
        term.is_active = payload.is_active
    term.updated_at = datetime.now(timezone.utc)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Thuật ngữ bị trùng trong bảng thuật ngữ này.") from exc
    await db.refresh(term)
    return _serialize(term)


async def delete_term(
    db: AsyncSession,
    user_id: UUID,
    term_id: UUID,
    *,
    is_admin: bool = False,
) -> DeleteGlossaryTermResponse:
    term = await _get_owned_term(db, user_id, term_id, is_admin=is_admin)
    deleted_id = term.id
    await db.delete(term)
    await db.commit()
    return DeleteGlossaryTermResponse(deleted=True, id=deleted_id)


# ---------------------------------------------------------------------------
# Prompt injection
# ---------------------------------------------------------------------------


def _term_occurs(term: TranslationGlossaryTerm, source_text: str, folded_text: str) -> bool:
    needle = term.source_term
    if not needle:
        return False
    haystack = source_text if term.case_sensitive else folded_text
    if not term.case_sensitive:
        needle = needle.casefold()
    # Word-boundary match for Latin-like terms; plain substring for CJK/Thai (no word spaces).
    if re.fullmatch(r"[\w\s'\-.]+", needle) and needle.isascii():
        return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None
    return needle in haystack


def select_terms_for_prompt(
    terms: Iterable[TranslationGlossaryTerm],
    source_text: str,
    *,
    market_id: UUID | None,
    max_terms: int | None = None,
) -> list[TranslationGlossaryTerm]:
    """Pick active terms that occur in the source text; market terms override global ones."""
    limit = settings.GLOSSARY_MAX_TERMS_PER_PROMPT if max_terms is None else max_terms
    if limit <= 0:
        return []
    folded = (source_text or "").casefold()
    chosen: dict[str, TranslationGlossaryTerm] = {}
    for term in terms:
        if not term.is_active:
            continue
        if term.market_id is not None and term.market_id != market_id:
            continue
        key = term.source_term.casefold()
        existing = chosen.get(key)
        if existing is not None and existing.market_id is not None and term.market_id is None:
            continue
        if not _term_occurs(term, source_text or "", folded):
            continue
        chosen[key] = term
    # Longer terms first so multi-word entries take precedence over their sub-terms.
    ordered = sorted(chosen.values(), key=lambda t: (-len(t.source_term), t.source_term.casefold()))
    return ordered[:limit]


def render_glossary_block(terms: Sequence[TranslationGlossaryTerm]) -> str:
    if not terms:
        return ""
    lines = [
        "",
        "BẢNG THUẬT NGỮ BẮT BUỘC:",
        "Khi câu gốc chứa thuật ngữ bên trái, luôn dịch đúng bằng cụm bên phải "
        "(giữ nguyên cách viết, chỉ đổi đuôi ngữ pháp khi ngôn ngữ đích bắt buộc).",
    ]
    for term in terms:
        line = f'- "{term.source_term}" => "{term.target_term}"'
        if term.note:
            line += f" (ghi chú: {term.note})"
        lines.append(line)
    return "\n".join(lines)


async def build_glossary_prompt_block(
    db: AsyncSession,
    *,
    owner_id: UUID,
    market_id: UUID,
    source_text: str,
) -> tuple[str, int]:
    """Load the owner's global + market terms and render the block for terms found in the text."""
    stmt = select(TranslationGlossaryTerm).where(
        TranslationGlossaryTerm.user_id == owner_id,
        TranslationGlossaryTerm.is_active.is_(True),
        or_(
            TranslationGlossaryTerm.market_id.is_(None),
            TranslationGlossaryTerm.market_id == market_id,
        ),
    )
    rows = list((await db.execute(stmt)).scalars().all())
    selected = select_terms_for_prompt(rows, source_text, market_id=market_id)
    return render_glossary_block(selected), len(selected)
