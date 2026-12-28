"""Batched LLM translation of SRT cues (fill/condense reflection passes) and single-cue condense."""

import asyncio
from dataclasses import dataclass, field
import json
import logging
import re
from pathlib import Path
import time
from typing import Awaitable, Callable

import httpx

from backend.app.core.config import settings
from backend.app.modules.translation import translation_language, translation_providers
from backend.app.modules.translation.claude_client import SrtTranslationError, build_translation_chain
from backend.app.modules.translation.translation_alignment import accept_entries, source_key
from backend.app.modules.translation.translation_batch_cache import _read_cached_batch, _write_cached_batch
from backend.app.modules.translation.translation_cue_context import compute_cue_slot_sec
from backend.app.modules.translation.translation_state import TranslationPausedError
from backend.app.shared.srt_utils import SrtCue

logger = logging.getLogger(__name__)


TRANSLATION_BATCH_SIZE = 50
# Lines that came back on the wrong number are sent again in small groups, then one by one.
_REPAIR_GROUP_SIZE = 10
_REPAIR_CONTEXT_LINES = 3
_CHINESE_CHARACTER = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_PROGRESS_MIN_STEP_PCT = 5
_PROGRESS_MIN_INTERVAL_SEC = 3.0


_COPY_SOURCE_RULE = (
    "Mỗi khối trả về đúng một bản dịch: không gộp, không tách khối, dù câu bị ngắt giữa chừng. "
    "Với từng khối, chép nguyên trường source trước rồi mới viết text là bản dịch của chính khối đó."
)


@dataclass(slots=True)
class TranslationExecutionResult:
    cues: list[SrtCue]
    input_tokens: int
    output_tokens: int
    cost_usd: float
    model_name: str
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    provider_usage: list["translation_providers.ProviderUsage"] = field(default_factory=list)


async def translate_srt_cues_with_claude(
    cues: list[SrtCue],
    *,
    system_prompt: str,
    chars_per_second: float,
    api_key: str,
    model_name: str,
    input_cost_per_mtok: float,
    output_cost_per_mtok: float,
    batch_size: int = TRANSLATION_BATCH_SIZE,
    concurrency: int | None = None,
    on_progress: Callable[[int], Awaitable[None]] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    cache_dir: Path | None = None,
    should_pause: Callable[[], bool] | None = None,
    speaker_roles: dict[int, str] | None = None,
    provider_chain: "translation_providers.TranslationProviderChain | None" = None,
    target_language: str = "",
    market_code: str | None = None,
) -> TranslationExecutionResult:
    if not cues:
        return TranslationExecutionResult(
            cues=[],
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            model_name=model_name,
        )
    if provider_chain is None:
        if not api_key:
            raise SrtTranslationError(
                "Thiếu ANTHROPIC_API_KEY để gọi Claude API dịch phụ đề."
            )
        provider_chain = build_translation_chain(
            [
                translation_providers.TranslationProviderConfig(
                    name=translation_providers.PROVIDER_ANTHROPIC,
                    api_key=api_key,
                    model=model_name,
                    input_cost_per_mtok=input_cost_per_mtok,
                    output_cost_per_mtok=output_cost_per_mtok,
                )
            ]
        )
    if provider_chain.primary is None:
        raise SrtTranslationError(
            "Chưa cấu hình API key cho nhà cung cấp dịch thuật nào trong chuỗi dự phòng."
        )
    chain = provider_chain
    target = translation_language.resolve_target_language(market_code, target_language)
    lang_label = target.name or "ngôn ngữ đích"

    def _wrong_language(entries: dict[int, str]) -> bool:
        return translation_language.batch_language_mismatch(list(entries.values()), target)

    def _entries(parsed: list[dict]) -> dict[int, str]:
        entries: dict[int, str] = {}
        for entry in parsed:
            if not isinstance(entry, dict) or "index" not in entry:
                continue
            try:
                idx = int(entry["index"])
            except (TypeError, ValueError):
                continue
            entries[idx] = str(entry.get("text") or "").strip()
        return entries

    # Languages known to be written without Chinese characters (an unknown code may be Chinese).
    no_chinese = target.code is not None and target.code != "ja"

    def _accept(sent: list[dict], reply: list[dict]) -> dict[int, str]:
        """Lines on the right number that were really translated, not copied."""
        return {
            index: text
            for index, text in accept_entries(sent, reply).items()
            if not (no_chinese and _CHINESE_CHARACTER.search(text))
        }

    async def _llm_call(user_payload: str) -> tuple[list[dict], int, int, int, int]:
        try:
            return await chain.call(
                client,
                system_prompt=system_prompt,
                user_payload=user_payload,
            )
        except translation_providers.TranslationProviderError as exc:
            raise SrtTranslationError(str(exc)) from exc

    translated_map: dict[int, str] = {}
    total_input_tokens = 0
    total_cache_write_tokens = 0
    total_cache_read_tokens = 0
    total_output_tokens = 0
    total_batches = max(1, (len(cues) + batch_size - 1) // batch_size)
    max_concurrency = max(
        1,
        min(8, int(concurrency or settings.CLAUDE_TRANSLATION_CONCURRENCY)),
    )
    sem = asyncio.Semaphore(max_concurrency)
    progress_lock = asyncio.Lock()
    completed_batches = 0
    last_reported_pct = -1
    last_reported_at = 0.0

    async def _emit_progress(pct: int, *, force: bool = False) -> None:
        nonlocal last_reported_pct, last_reported_at
        if on_progress is None:
            return
        now = time.monotonic()
        if not force:
            if pct == last_reported_pct:
                return
            if (
                pct < 95
                and (pct - last_reported_pct) < _PROGRESS_MIN_STEP_PCT
                and (now - last_reported_at) < _PROGRESS_MIN_INTERVAL_SEC
            ):
                return
        elif pct == last_reported_pct:
            return
        try:
            await on_progress(pct)
            last_reported_pct = pct
            last_reported_at = time.monotonic()
        except Exception as exc:
            logger.warning(
                "Translation progress callback skipped (pct=%d): %s",
                pct,
                exc,
            )

    pending_batch_indices: list[int] = []
    for batch_idx in range(total_batches):
        if should_pause is not None and should_pause():
            raise TranslationPausedError("Đã tạm dừng dịch theo yêu cầu người dùng.")
        cached_batch = _read_cached_batch(cache_dir, batch_idx)
        if cached_batch is not None and not _wrong_language(cached_batch):
            translated_map.update(cached_batch)
            completed_batches += 1
        else:
            pending_batch_indices.append(batch_idx)

    if completed_batches > 0:
        pct = min(95, int((completed_batches / total_batches) * 90) + 5)
        await _emit_progress(pct, force=True)

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(120.0, connect=15.0),
        transport=transport,
    ) as client:
        async def _translate_batch(batch_idx: int) -> None:
            nonlocal total_input_tokens, total_cache_write_tokens, total_cache_read_tokens, total_output_tokens, completed_batches
            if should_pause is not None and should_pause():
                raise TranslationPausedError("Đã tạm dừng dịch theo yêu cầu người dùng.")

            batch_start = batch_idx * batch_size
            chunk = cues[batch_start : batch_start + batch_size]
            items = []
            has_speaker_tags = False
            for local_offset, cue in enumerate(chunk):
                dur = compute_cue_slot_sec(cues, batch_start + local_offset)
                max_chars = max(1, round(chars_per_second * dur))
                item_payload: dict[str, object] = {
                    "index": cue.index,
                    "source": source_key(cue.text),
                    "duration_sec": dur,
                    "max_chars": max_chars,
                    "text": cue.text,
                }
                if speaker_roles:
                    role_label = speaker_roles.get(cue.index)
                    if role_label:
                        item_payload["speaker"] = role_label
                        has_speaker_tags = True
                items.append(item_payload)

            speaker_hint = (
                " Trường speaker (Nam/Nữ) cho biết giới tính người nói để chọn xưng hô tự nhiên."
                if has_speaker_tags
                else ""
            )
            user_message = (
                f"Dịch danh sách khối phụ đề sau sang {lang_label} và gọi công cụ submit_srt_translations "
                f"với đầy đủ số lượng và đúng trường index của từng khối. {_COPY_SOURCE_RULE}{speaker_hint}\n\n"
                + json.dumps(items, ensure_ascii=False)
            )

            # Hold one concurrency slot for the full batch (Pass 1 + optional fill/condense)
            # so each batch caches and advances progress smoothly instead of stalling at 5%
            # behind all remaining Pass-1 batches in the FIFO semaphore queue.
            async with sem:
                if should_pause is not None and should_pause():
                    raise TranslationPausedError("Đã tạm dừng dịch theo yêu cầu người dùng.")
                parsed_items, in_tok, out_tok, cw_tok, cr_tok = await _llm_call(user_message)
                batch_entries = _accept(items, parsed_items)

                if _wrong_language(_entries(parsed_items)):
                    logger.warning(
                        "Translation batch %d came back outside %s; translating it again",
                        batch_idx,
                        lang_label,
                    )
                    retry_message = (
                        f"Bản dịch trước không viết bằng {lang_label}. Dịch lại toàn bộ các khối sau "
                        f"sang {lang_label}, chỉ dùng {lang_label}, rồi gọi công cụ "
                        f"submit_srt_translations với đầy đủ số lượng và đúng trường index. {_COPY_SOURCE_RULE}\n\n"
                        + json.dumps(items, ensure_ascii=False)
                    )
                    r_items, r_in, r_out, r_cw, r_cr = await _llm_call(retry_message)
                    in_tok += r_in
                    out_tok += r_out
                    cw_tok += r_cw
                    cr_tok += r_cr
                    batch_entries = _accept(items, r_items)

                async def _ask_again(group: list[dict], message: str) -> list[dict]:
                    nonlocal in_tok, out_tok, cw_tok, cr_tok
                    if should_pause is not None and should_pause():
                        raise TranslationPausedError("Đã tạm dừng dịch theo yêu cầu người dùng.")
                    g_items, g_in, g_out, g_cw, g_cr = await _llm_call(
                        message + json.dumps(group, ensure_ascii=False)
                    )
                    in_tok += g_in
                    out_tok += g_out
                    cw_tok += g_cw
                    cr_tok += g_cr
                    return g_items

                def _missing() -> list[dict]:
                    return [i for i in items if i["text"].strip() and i["index"] not in batch_entries]

                # Lines without a trusted translation. Filling only the numbers the model left
                # out would hide a shift in the middle of the batch.
                misplaced = _missing()
                for pos in range(0, len(misplaced), _REPAIR_GROUP_SIZE):
                    group = misplaced[pos : pos + _REPAIR_GROUP_SIZE]
                    first = batch_start + items.index(group[0])
                    last = batch_start + items.index(group[-1])
                    before = [c.text for c in cues[max(0, first - _REPAIR_CONTEXT_LINES) : first]]
                    after = [c.text for c in cues[last + 1 : last + 1 + _REPAIR_CONTEXT_LINES]]
                    reply = await _ask_again(
                        group,
                        f"Dịch từng khối phụ đề sau sang {lang_label} theo đúng max_chars rồi gọi công cụ "
                        f"submit_srt_translations với đúng trường index. {_COPY_SOURCE_RULE}{speaker_hint}\n"
                        f"Lời thoại ngay trước (chỉ để hiểu mạch chuyện, không dịch): {' / '.join(before) or '-'}\n"
                        f"Lời thoại ngay sau (chỉ để hiểu mạch chuyện, không dịch): {' / '.join(after) or '-'}\n\n",
                    )
                    batch_entries.update(_accept(group, reply))
                stubborn = _missing()
                for item in stubborn:
                    # A single line cannot land on another one, so its number and source do not matter.
                    reply = await _ask_again(
                        [item],
                        f"Dịch khối phụ đề sau sang {lang_label} theo đúng max_chars rồi gọi công cụ "
                        f"submit_srt_translations.{speaker_hint}\n\n",
                    )
                    # The model may split even a single line; both halves belong to it.
                    parts = [str(r.get("text") or "").strip() for r in reply if isinstance(r, dict)]
                    text = " ".join(part for part in parts if part)
                    if text:
                        batch_entries[item["index"]] = text
                if misplaced:
                    logger.warning(
                        "event=translation_realigned batch=%d lines=%d single=%d still_chinese=%d",
                        batch_idx,
                        len(misplaced),
                        len(stubborn),
                        sum(1 for t in batch_entries.values() if no_chinese and _CHINESE_CHARACTER.search(t)),
                    )

                over_budget_items = [
                    {
                        "index": item["index"],
                        "source": item["source"],
                        "duration_sec": item["duration_sec"],
                        "max_chars": item["max_chars"],
                        "text": batch_entries.get(item["index"], ""),
                    }
                    for item in items
                    if len(batch_entries.get(item["index"], ""))
                    > max(round(item["max_chars"] * 1.35), item["max_chars"] + 8)
                ]
                if over_budget_items:
                    condense_message = (
                        "Các khối phụ đề dưới đây đang dài hơn ngân sách ký tự (max_chars) để đọc lồng tiếng khớp hình. "
                        f"Hãy rút gọn từng khối, giữ nguyên {lang_label}, ý chính và sắc thái tự nhiên, "
                        "bắt buộc độ dài <= max_chars rồi gọi công cụ submit_srt_translations với đúng index. "
                        f"{_COPY_SOURCE_RULE}\n\n"
                        + json.dumps(over_budget_items, ensure_ascii=False)
                    )
                    try:
                        c_items, c_in, c_out, c_cw, c_cr = await _llm_call(condense_message)
                        in_tok += c_in
                        out_tok += c_out
                        cw_tok += c_cw
                        cr_tok += c_cr
                        condensed_count = 0
                        for idx, candidate in _accept(over_budget_items, c_items).items():
                            current = batch_entries.get(idx, "")
                            # A condensed line that drifted out of the target language would
                            # replace a correct first-pass line, so keep the original instead.
                            if (
                                len(candidate) < len(current)
                                and not _wrong_language({idx: candidate})
                            ):
                                batch_entries[idx] = candidate
                                condensed_count += 1
                        if condensed_count:
                            logger.info(
                                "Auto-condensed %d/%d over-budget cues in translation batch %d",
                                condensed_count,
                                len(over_budget_items),
                                batch_idx,
                            )
                    except Exception as exc:
                        logger.warning(
                            "Over-budget condensation pass skipped for batch %d: %s",
                            batch_idx,
                            type(exc).__name__,
                        )

            if _wrong_language(batch_entries):
                raise SrtTranslationError(
                    f"Lô câu {chunk[0].index}-{chunk[-1].index} vẫn bị dịch sai ngôn ngữ, "
                    f"không phải {lang_label}, sau khi dịch lại. Hãy chạy dịch lại."
                )
            _write_cached_batch(cache_dir, batch_idx, batch_entries)

            async with progress_lock:
                total_input_tokens += in_tok
                total_cache_write_tokens += cw_tok
                total_cache_read_tokens += cr_tok
                total_output_tokens += out_tok
                translated_map.update(batch_entries)
                completed_batches += 1
                pct = min(95, int((completed_batches / total_batches) * 90) + 5)
                await _emit_progress(pct, force=(completed_batches == total_batches))

        if pending_batch_indices:
            await asyncio.gather(*(_translate_batch(i) for i in pending_batch_indices))

    output_cues = [
        SrtCue(
            index=cue.index,
            start=cue.start,
            end=cue.end,
            text=translated_map.get(cue.index, cue.text),
        )
        for cue in cues
    ]
    usage = chain.usage_breakdown()
    cost_usd = round(sum(u.cost_usd for u in usage), 6)
    return TranslationExecutionResult(
        cues=output_cues,
        input_tokens=total_input_tokens,
        output_tokens=total_output_tokens,
        cost_usd=cost_usd,
        model_name=chain.model_label or model_name,
        cache_write_tokens=total_cache_write_tokens,
        cache_read_tokens=total_cache_read_tokens,
        provider_usage=usage,
    )


async def condense_single_cue_text(
    text: str,
    *,
    max_chars: int,
    target_language: str | None = None,
    force_translate: bool = False,
) -> str | None:
    """Shorten or translate a single subtitle cue via Claude while preserving core meaning."""
    cleaned = (text or "").strip()
    target_limit = max(6, int(max_chars))
    if not cleaned:
        return None
    if not force_translate and len(cleaned) <= target_limit:
        return None
    chain = build_translation_chain(
        translation_providers.resolve_provider_configs(
            translation_providers.default_provider_chain()
        )
    )
    if chain.primary is None:
        return None

    lang_hint = f" sang {target_language}" if target_language else ""
    if force_translate:
        system_prompt = (
            "Bạn là biên tập viên lồng tiếng phim chuyên nghiệp. "
            f"Nhiệm vụ: dịch và chuẩn hóa câu thoại sau{lang_hint} để giọng đọc TTS phát âm tự nhiên, "
            "không giữ lại chữ ngoại ngữ khó đọc, giữ đúng ý chính và độ dài <= max_chars. "
            "Luôn trả lời qua công cụ submit_srt_translations."
        )
        user_payload = (
            "Dịch và chuẩn hóa khối phụ đề sau sang ngôn ngữ đích rồi gọi submit_srt_translations:\n\n"
            + json.dumps(
                [{"index": 1, "source": source_key(cleaned), "max_chars": target_limit, "text": cleaned}],
                ensure_ascii=False,
            )
        )
    else:
        system_prompt = (
            "Bạn là biên tập viên lồng tiếng phim chuyên nghiệp. "
            f"Nhiệm vụ: rút gọn câu thoại{lang_hint} sao cho thật tự nhiên, dễ đọc, giữ đúng ý chính "
            "và tuyệt đối không vượt quá số ký tự max_chars. Luôn trả lời qua công cụ submit_srt_translations."
        )
        user_payload = (
            "Rút gọn khối phụ đề sau xuống tối đa max_chars ký tự rồi gọi submit_srt_translations:\n\n"
            + json.dumps(
                [{"index": 1, "source": source_key(cleaned), "max_chars": target_limit, "text": cleaned}],
                ensure_ascii=False,
            )
        )
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            parsed_items, *_ = await chain.call(
                client,
                system_prompt=system_prompt,
                user_payload=user_payload,
            )
        for entry in parsed_items:
            if isinstance(entry, dict):
                candidate = str(entry.get("text") or "").strip()
                if not candidate:
                    continue
                if force_translate and candidate != cleaned:
                    return candidate
                if not force_translate and len(candidate) < len(cleaned):
                    return candidate
    except Exception as exc:
        logger.warning("Single-cue auto-condense/translate failed: %s", type(exc).__name__)
    return None
