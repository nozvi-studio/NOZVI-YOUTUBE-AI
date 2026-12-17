"""Build the original-vs-translated SRT compare view for a task (Step 2 review UI)."""

import json
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.models.market import Market
from backend.app.models.transvoice import DubTask
from backend.app.modules.speakers import speaker_review
from backend.app.schemas.transvoice import (
    AvailableTranslationItem,
    CueMarketTranslation,
    SrtCompareCueResponse,
    TaskSrtCompareResponse,
)
from backend.app.shared import media_processor
from backend.app.shared.srt_utils import SrtCue, parse_srt_cues
from backend.app.modules.translation.translated_srt_files import (
    list_task_translated_srt_files,
    resolve_existing_translated_srt_path,
)
from backend.app.modules.translation.translation_cue_context import _cue_duration_sec


async def build_task_srt_compare(
    task: DubTask,
    db: AsyncSession,
    *,
    data_dir: Path | None = None,
    market_code: str | None = None,
    include_all_markets: bool = False,
) -> TaskSrtCompareResponse:
    root = (data_dir or Path(settings.MEDIA_DATA_DIR)).resolve()
    orig_path = media_processor.resolve_srt_file_path(
        root,
        task.file_name,
        folder_name=task.resolved_output_folder_id or task.target_output_folder_id,
    )
    if not orig_path.is_file():
        orig_path = media_processor.resolve_srt_file_path(root, task.file_name)

    has_original = orig_path.is_file()
    original_text = orig_path.read_text(encoding="utf-8") if has_original else ""
    orig_cues = parse_srt_cues(original_text)
    sidecar = root / ".narration" / str(task.id) / "speakers.json"
    speakers_by_index = {}
    speaker_count = None
    if sidecar.is_file():
        analysis = json.loads(sidecar.read_text(encoding="utf-8"))
        if analysis.get("source") == speaker_review.digest(original_text):
            if "mode" not in analysis:
                from backend.app.modules.narration.narration import verify_media_owner
                await verify_media_owner(db, task)
                analysis = await speaker_review.analyze(task, original_text)
            speaker_count = analysis.get("speakerCount")
            speakers_by_index = {row["index"]: row for row in analysis["rows"] if row["index"]}

    translated_files = list_task_translated_srt_files(root, task)

    # Load user's markets (plus any assigned target_market_ids) to enrich all tabs
    assigned_ids_raw: list[str] = [str(mid) for mid in (task.target_market_ids or []) if mid]
    if not assigned_ids_raw and task.target_market_id is not None:
        assigned_ids_raw = [str(task.target_market_id)]
    assigned_uuids: list[UUID] = []
    for mid_str in assigned_ids_raw:
        try:
            assigned_uuids.append(UUID(mid_str))
        except (TypeError, ValueError):
            continue

    markets_by_code: dict[str, Market] = {}
    markets_by_id: dict[str, Market] = {}
    selected_task_market: Market | None = None
    try:
        from sqlalchemy import or_

        market_filter = (
            or_(Market.user_id == task.user_id, Market.id.in_(assigned_uuids))
            if assigned_uuids
            else (Market.user_id == task.user_id)
        )
        all_markets_res = await db.execute(select(Market).where(market_filter))
        all_markets = list(all_markets_res.scalars().all())
        for m in all_markets:
            code_u = m.code.upper()
            markets_by_code[code_u] = m
            markets_by_id[str(m.id)] = m
            if task.target_market_id and m.id == task.target_market_id:
                selected_task_market = m
    except Exception:
        # Fallback for lightweight unit-test session doubles supporting only scalar_one_or_none
        if task.target_market_id is not None:
            selected_task_market = (
                await db.execute(
                    select(Market).where(Market.id == task.target_market_id)
                )
            ).scalar_one_or_none()
            if selected_task_market is not None:
                markets_by_code[selected_task_market.code.upper()] = selected_task_market
                markets_by_id[str(selected_task_market.id)] = selected_task_market

    # Build ordered union of assigned target_market_ids + any extra translated SRT files on disk
    mt_map = task.market_translations if isinstance(task.market_translations, dict) else {}
    assigned_ids: list[str] = assigned_ids_raw

    available_translations: list[AvailableTranslationItem] = []
    seen_codes: set[str] = set()

    for mid_str in assigned_ids:
        m_info = markets_by_id.get(mid_str)
        if m_info is None:
            continue
        code = m_info.code.upper()
        if code in seen_codes:
            continue
        seen_codes.add(code)
        file_path = translated_files.get(code)
        has_file = file_path is not None and file_path.is_file()
        mt_entry = mt_map.get(mid_str) if isinstance(mt_map.get(mid_str), dict) else {}
        entry_status = str(mt_entry.get("status") or ("completed" if has_file else "idle"))
        entry_pct = int(mt_entry.get("progressPct") or (100 if has_file else 0))
        entry_err = mt_entry.get("errorMessage")
        available_translations.append(
            AvailableTranslationItem(
                market_id=str(m_info.id),
                market_code=code,
                market_name=m_info.name,
                target_language=m_info.target_language,
                chars_per_second=float(m_info.chars_per_second),
                file_name=file_path.name if has_file and file_path else "",
                has_translated_srt=has_file,
                translate_status=entry_status,
                translate_progress_pct=entry_pct,
                error_message=str(entry_err) if entry_err else None,
            )
        )

    for code, file_path in translated_files.items():
        if code in seen_codes:
            continue
        seen_codes.add(code)
        m_info = markets_by_code.get(code)
        mid_str = str(m_info.id) if m_info else None
        mt_entry = mt_map.get(mid_str) if (mid_str and isinstance(mt_map.get(mid_str), dict)) else {}
        available_translations.append(
            AvailableTranslationItem(
                market_id=mid_str,
                market_code=code,
                market_name=m_info.name if m_info else code,
                target_language=m_info.target_language if m_info else code,
                chars_per_second=float(m_info.chars_per_second) if m_info else 15.0,
                file_name=file_path.name,
                has_translated_srt=True,
                translate_status=str(mt_entry.get("status") or "completed"),
                translate_progress_pct=int(mt_entry.get("progressPct") or 100),
                error_message=str(mt_entry.get("errorMessage")) if mt_entry.get("errorMessage") else None,
            )
        )

    avail_by_code = {item.market_code.upper(): item for item in available_translations}
    requested_code = (market_code or "").strip().upper() or None
    active_code: str | None = None
    trans_path: Path | None = None

    if requested_code and (requested_code in translated_files or requested_code in avail_by_code):
        active_code = requested_code
        trans_path = translated_files.get(requested_code)
    elif selected_task_market and selected_task_market.code.upper() in translated_files:
        active_code = selected_task_market.code.upper()
        trans_path = translated_files[active_code]
    else:
        existing_default = resolve_existing_translated_srt_path(root, task)
        if existing_default is not None:
            trans_path = existing_default
            for code, path in translated_files.items():
                if path == existing_default:
                    active_code = code
                    break
        elif translated_files:
            active_code, trans_path = next(iter(translated_files.items()))
        elif available_translations:
            active_code = available_translations[0].market_code

    active_market = (
        markets_by_code.get(active_code) if active_code else None
    ) or selected_task_market
    active_item = avail_by_code.get(active_code) if active_code else None

    chars_per_second = (
        float(active_item.chars_per_second)
        if active_item
        else (float(active_market.chars_per_second) if active_market else 15.0)
    )

    has_translated = trans_path is not None and trans_path.is_file()
    trans_cues: list[SrtCue] = (
        parse_srt_cues(trans_path.read_text(encoding="utf-8"))
        if has_translated and trans_path is not None
        else []
    )
    trans_by_index = {cue.index: cue.text for cue in trans_cues}

    # Pre-parse all translated SRT files when side-by-side multi-market view is requested
    all_market_parsed: dict[str, tuple[list[SrtCue], dict[int, str], float]] = {}
    if include_all_markets:
        for item in available_translations:
            code = item.market_code.upper()
            fpath = translated_files.get(code)
            if fpath is not None and fpath.is_file():
                parsed_cues = parse_srt_cues(fpath.read_text(encoding="utf-8"))
                all_market_parsed[code] = (
                    parsed_cues,
                    {c.index: c.text for c in parsed_cues},
                    float(item.chars_per_second),
                )

    compare_rows: list[SrtCompareCueResponse] = []
    for pos, cue in enumerate(orig_cues):
        dur = _cue_duration_sec(cue)
        max_chars = max(1, round(chars_per_second * dur))
        translated_text = trans_by_index.get(cue.index)
        if translated_text is None and pos < len(trans_cues):
            translated_text = trans_cues[pos].text
        translated_text = translated_text or ""
        char_count = len(translated_text)

        per_market_translations: dict[str, CueMarketTranslation] = {}
        if include_all_markets:
            for code, (m_cues, m_by_idx, m_cps) in all_market_parsed.items():
                m_text = m_by_idx.get(cue.index)
                if m_text is None and pos < len(m_cues):
                    m_text = m_cues[pos].text
                m_text = m_text or ""
                m_max = max(1, round(m_cps * dur))
                m_len = len(m_text)
                per_market_translations[code] = CueMarketTranslation(
                    translated_text=m_text,
                    translated_char_count=m_len,
                    max_chars=m_max,
                    over_budget=bool(m_text) and m_len > m_max,
                )

        compare_rows.append(
            SrtCompareCueResponse(
                speaker=speakers_by_index.get(cue.index, {}).get("speaker"),
                speakers=speakers_by_index.get(cue.index, {}).get("speakers", []),
                warnings=speakers_by_index.get(cue.index, {}).get("warnings", []),
                index=cue.index,
                start=cue.start,
                end=cue.end,
                duration_sec=dur,
                max_chars=max_chars,
                original_text=cue.text,
                translated_text=translated_text,
                translated_char_count=char_count,
                over_budget=bool(translated_text) and char_count > max_chars,
                translations_by_market=per_market_translations,
            )
        )

    effective_translate_status = (
        active_item.translate_status
        if active_item is not None
        else (task.translate_status or "idle")
    )
    effective_translate_pct = (
        active_item.translate_progress_pct
        if active_item is not None
        else int(task.translate_progress_pct or 0)
    )
    effective_translate_err = (
        active_item.error_message
        if active_item is not None
        else task.translate_error_message
    )

    return TaskSrtCompareResponse(
        speaker_count=speaker_count,
        task_id=task.id,
        file_name=task.file_name,
        srt_status=task.status,
        translate_status=effective_translate_status,
        translate_progress_pct=effective_translate_pct,
        translate_error_message=effective_translate_err,
        has_original_srt=has_original,
        has_translated_srt=has_translated,
        market_id=active_market.id if active_market else task.target_market_id,
        market_code=active_code or (active_market.code if active_market else None),
        market_name=active_market.name if active_market else active_code,
        target_language=active_market.target_language if active_market else active_code,
        chars_per_second=chars_per_second,
        translation_model=settings.CLAUDE_TRANSLATION_MODEL,
        available_translations=available_translations,
        cues=compare_rows,
    )
