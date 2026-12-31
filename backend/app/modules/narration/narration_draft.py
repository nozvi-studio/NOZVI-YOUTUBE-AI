"""Narration draft lifecycle: SRT inputs, review preparation, edits, provider config and output paths."""

from collections import defaultdict
from pathlib import Path
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from backend.app.core import local_db
from backend.app.core.config import settings
from backend.app.core.database import AsyncSessionLocal
from backend.app.models.market import MarketGlobalConfig
from backend.app.models.transvoice import DubTask
from backend.app.modules.narration.narration_errors import ReviewError
from backend.app.modules.speakers import climax_voice
from backend.app.modules.speakers import speaker_review as speakers
from backend.app.modules.speakers import voice_roles
from backend.app.modules.translation.srt_translator import resolve_translated_srt_for_market
from backend.app.modules.tts import tts_gemini
from backend.app.modules.tts import tts_voice_samples
from backend.app.shared.srt_utils import parse_srt_cues, _ts_to_ms


def auto_assign_unresolved_speakers(lines: list[dict]) -> list[dict]:
    """Fill any unresolved speaker=0 cues from nearest resolved cue (fallback majority/male) for auto-TTS."""
    male_count = sum(1 for l in lines if l.get("speaker") == 1)
    female_count = sum(1 for l in lines if l.get("speaker") == 2)
    default_speaker = 2 if female_count > male_count else 1
    last_known = default_speaker
    resolved: list[dict] = []
    for line in lines:
        spk = line.get("speaker", 0)
        if spk in (1, 2):
            last_known = spk
            assigned = spk
        else:
            assigned = last_known
        cleaned_warnings = voice_roles.sanitize_warnings(assigned, line.get("warnings", []))
        resolved.append(
            {
                **line,
                "speaker": assigned,
                "warnings": cleaned_warnings,
                "confirmed": True,
            }
        )
    return resolved


def missing_voice_error(role: str, market_code: str) -> ReviewError:
    label = "nam" if role == "male" else "nữ"
    return ReviewError(
        f"Máy này thiếu file giọng {label} của thị trường {market_code}. "
        "Hãy chọn lại giọng trong mục Thị trường."
    )


async def attach_provider_config(db, task, market, draft: dict) -> None:
    """Validate and attach active global TTS provider config onto a narration draft."""
    if fingerprint(*inputs(task, market)) != draft["fingerprint"]:
        raise ReviewError("Phụ đề đã thay đổi. Hãy phân tích lại.")
    if local_db.is_sqlite_session(db):
        async with AsyncSessionLocal() as cloud_db:
            config = await cloud_db.get(MarketGlobalConfig, 1)
    else:
        config = await db.get(MarketGlobalConfig, 1)
    from backend.app.modules.tts import provider_choice, tts_vina

    provider = provider_choice.provider_for_market(provider_choice.active_provider(config), market)
    spoken_lines = [line for line in draft["lines"] if _has_speakable_text(line.get("text"))]
    if not spoken_lines:
        raise ReviewError("Không có câu thoại nào có nội dung để tạo giọng đọc.")
    used_roles = {draft["voices"][str(line["speaker"])] for line in spoken_lines}
    climax_cfg = climax_voice.normalize_climax_config(getattr(market, "tts_climax_config", None))
    draft["climax"] = {k: climax_cfg[k] for k in ("enabled", "threshold", "gainDb", "geminiStyle")}
    if provider == "omnivoice":
        from backend.app.modules.tts import voice_catalog

        ref_paths = {
            "male": getattr(market, "tts_ref_audio_male", "") or "",
            "female": getattr(market, "tts_ref_audio_female", "") or "",
        }
        ref_texts = {
            "male": getattr(market, "tts_ref_text_male", "") or "",
            "female": getattr(market, "tts_ref_text_female", "") or "",
        }
        catalog_lang = voice_catalog.resolve_catalog_language(
            getattr(market, "code", ""),
            getattr(market, "target_language", ""),
        )
        ref_hashes: dict[str, str] = {}
        ref_seeds: dict[str, int] = {}
        effective_paths: dict[str, str] = {"male": "", "female": ""}
        for role in used_roles:
            resolved_file = tts_voice_samples.resolve_voice_sample_file(ref_paths[role])
            matched_catalog = voice_catalog.find_voice_by_relative_path(ref_paths[role])
            if resolved_file is None and ref_paths[role].strip():
                raise missing_voice_error(role, market.code)
            if resolved_file is None:
                fallback = voice_catalog.get_recommended_voice(catalog_lang, role)
                if fallback is not None:
                    resolved_file = fallback.wav_path
                    effective_paths[role] = fallback.relative_path
                    ref_texts[role] = fallback.ref_text
                    matched_catalog = fallback
            else:
                effective_paths[role] = ref_paths[role]
            if resolved_file is not None:
                ref_hashes[role] = tts_voice_samples.file_sha256(resolved_file)
                ref_seeds[role] = voice_catalog.stable_seed_for_voice(
                    explicit_seed=matched_catalog.seed if matched_catalog else None,
                    ref_hash=ref_hashes[role],
                    role=role,
                )
            else:
                ref_seeds[role] = voice_catalog.stable_seed_for_voice(
                    ref_hash=None,
                    role=role,
                )
        # Climax reference samples (optional): keyed "<role>_climax"; missing ones fall
        # back to the normal sample of the role at render time.
        for role in used_roles:
            climax_rel = climax_cfg["refAudio"].get(role) or ""
            climax_file = tts_voice_samples.resolve_voice_sample_file(climax_rel) if climax_rel else None
            if climax_file is not None:
                key = role + climax_voice.CLIMAX_SUFFIX
                effective_paths[key] = climax_rel
                ref_texts[key] = climax_cfg["refText"].get(role) or ""
                ref_hashes[key] = tts_voice_samples.file_sha256(climax_file)
        draft.update(
            provider="omnivoice",
            refAudio=effective_paths,
            refText=ref_texts,
            refHash=ref_hashes,
            refSeed=ref_seeds,
            rate=market.tts_speaking_rate,
        )
    elif provider == "gemini_tts":
        from backend.app.modules.markets import market_service

        if not market_service.resolve_gemini_api_key():
            raise ReviewError(
                "Máy này chưa có khóa Gemini. Liên hệ quản trị viên để được cấp khóa."
            )
        raw_male = (market.tts_voice_male or "").strip()
        raw_female = (market.tts_voice_female or "").strip()
        ids = {
            "male": raw_male if (raw_male and "-" not in raw_male) else tts_gemini.DEFAULT_GEMINI_VOICE_MALE,
            "female": raw_female if (raw_female and "-" not in raw_female) else tts_gemini.DEFAULT_GEMINI_VOICE_FEMALE,
        }
        effective_model = (
            (getattr(config, "gemini_tts_model", "") or "").strip()
            or settings.GEMINI_TTS_MODEL
        )
        draft.update(
            provider="gemini_tts",
            voiceIds=ids,
            model=effective_model,
            rate=market.tts_speaking_rate,
        )
    elif provider == tts_vina.PROVIDER:
        draft.update(
            provider=tts_vina.PROVIDER,
            voiceIds={
                role: tts_vina.voice_or_default(getattr(market, f"vina_voice_{role}", ""), role)
                for role in ("male", "female")
            },
            language=provider_choice.vina_language(market),
            rate=market.tts_speaking_rate,
        )
    else:
        raise ReviewError(
            "Nhà cung cấp giọng đọc đang chọn chưa dùng được. Hãy chọn lại ở bước Giọng đọc."
        )


async def verify_media_owner(db, task):
    if local_db.is_sqlite_session(db):
        return
    # Original files from older tasks share a basename-based directory.
    # Reject ambiguous ownership before playback or external synthesis.
    name = speakers.video(task).parent.name.lower()
    conflict = select(DubTask.id).where(DubTask.user_id != task.user_id, or_(
        func.lower(DubTask.resolved_output_folder_id) == name,
        func.lower(DubTask.target_output_folder_id) == name)).limit(1)
    if await db.scalar(conflict):
        raise ReviewError("Có nhiều tài khoản dùng chung tên video. Hãy dùng tên video riêng cho bản đọc.")


class Line(BaseModel):
    group: int = Field(ge=0)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text: str = Field(max_length=12000)
    speaker: int = Field(ge=0, le=2)
    confirmed: bool
    # None = keep the automatic climax decision; True/False = manual override.
    climax: bool | None = None


class Edits(BaseModel):
    version: int
    lines: list[Line] = Field(max_length=50000)
    voices: dict[int, Literal["male", "female"]]
    generate: bool = False


def inputs(task, market):
    orig = speakers.source(task)
    translated = resolve_translated_srt_for_market(Path(settings.MEDIA_DATA_DIR), task, market.code)
    if not orig.is_file():
        raise ReviewError("Chưa có phụ đề gốc trên máy xử lý.")
    if not translated:
        raise ReviewError("Hãy dịch phụ đề cho thị trường này trước khi tạo giọng đọc.")
    return orig.read_text(encoding="utf-8"), translated.read_text(encoding="utf-8")


def fingerprint(original, translation):
    return speakers.digest(original + "\0" + translation)


def _find_best_split_index(text: str, *, allow_midpoint_fallback: bool = False) -> int | None:
    """Find a natural split index near the middle of a long sentence."""
    n = len(text)
    if n < 12:
        return None
    low = max(4, int(n * 0.25))
    high = min(n - 4, int(n * 0.75))
    if low >= high:
        return None
    mid = n // 2
    for charset in (".!?。！？\n", ",;:，、；", " "):
        candidates = [i + 1 for i in range(low, high) if text[i] in charset]
        if candidates:
            return min(candidates, key=lambda idx: abs(idx - mid))
    if allow_midpoint_fallback and n >= 16:
        return mid
    return None


def auto_split_long_lines(
    lines: list[dict],
    *,
    chars_per_second: float = 15.0,
    max_chars: int = 100,
    max_duration_ms: int = 8000,
    min_part_ms: int = 600,
) -> list[dict]:
    """Automatically split overly long cues at natural punctuation/word boundaries."""
    cps = max(5.0, float(chars_per_second or 15.0))
    result: list[dict] = []

    def _split_one(item: dict, depth: int = 0) -> list[dict]:
        text = (item.get("text") or "").strip()
        start = int(item["start"])
        end = int(item["end"])
        dur_ms = end - start
        if depth >= 4 or dur_ms < min_part_ms * 2 or len(text) < 16:
            return [item]
        budget = max(32.0, cps * (dur_ms / 1000.0) * 1.35)
        too_long = (
            len(text) > max_chars
            or (dur_ms > max_duration_ms and len(text) > 30)
            or (dur_ms >= 1400 and len(text) > budget)
        )
        if not too_long:
            return [item]
        split_idx = _find_best_split_index(text, allow_midpoint_fallback=len(text) > max_chars)
        if split_idx is None:
            return [item]
        left_text = text[:split_idx].strip()
        right_text = text[split_idx:].strip()
        if len(left_text) < 4 or len(right_text) < 4:
            return [item]
        ratio = len(left_text) / float(len(left_text) + len(right_text))
        split_ms = start + round(dur_ms * ratio)
        split_ms = max(start + min_part_ms, min(end - min_part_ms, split_ms))
        if not (start < split_ms < end):
            return [item]
        left_item = {**item, "start": start, "end": split_ms, "text": left_text}
        right_item = {**item, "start": split_ms, "end": end, "text": right_text}
        return _split_one(left_item, depth + 1) + _split_one(right_item, depth + 1)

    for line in lines:
        result.extend(_split_one(line))
    return result


def is_empty_gap_line(line: dict) -> bool:
    """Return True for legacy diarization gap rows with no source SRT cue and no user-entered text."""
    return (
        not line.get("index")
        and not (line.get("original") or "").strip()
        and not (line.get("text") or "").strip()
    )


async def prepare(task, market):
    original, translation = inputs(task, market)
    data = await speakers.analyze(task, original, retry=True)
    translated = {(c.index, _ts_to_ms(c.start), _ts_to_ms(c.end)): c.text for c in parse_srt_cues(translation)}
    lines = []
    source_rows = [item for item in data["rows"] if not is_empty_gap_line(item)]
    for group, item in enumerate(source_rows):
        key = item["index"], item["start"], item["end"]
        warnings = list(item["warnings"])
        if item["index"] and key not in translated:
            warnings.append("Chưa có bản dịch khớp mốc thời gian")
        lines.append({**item, "group": group, "text": translated.get(key, ""),
                      "warnings": warnings, "confirmed": False})
    if not lines:
        raise ReviewError("Không tìm thấy câu thoại trong phụ đề.")
    lines = auto_split_long_lines(
        lines,
        chars_per_second=float(getattr(market, "chars_per_second", 15.0) or 15.0),
    )
    people = [{k:s[k] for k in ("id","key","start","end")} for s in data["catalog"]]
    draft = dict(lines=lines, mode=voice_roles.MODE, voices={}, speakers=people, speakerCount=data["speakerCount"],
                 generation=speakers.digest(str([p["key"] for p in people])),
                 fingerprint=fingerprint(original, translation), notice=data["notice"],
                 characters=data.get("characters") or [], genderEngine=data.get("genderEngine"))
    draft["voices"] = speakers.video_voices(task, draft)
    return draft


async def upgrade_review(db, task, row):
    """Keep translated edits and split boundaries while converting an existing review."""
    if not row or not row.draft.get("lines") or row.draft.get("mode") == voice_roles.MODE:
        return
    await verify_media_owner(db, task)
    source = speakers.source(task)
    data = await speakers.analyze(task, source.read_text(encoding="utf-8")) if source.is_file() else {}
    draft = row.draft
    mapping = {int(k): v for k, v in data.get("legacyRoles", {}).items()}
    for number, value in speakers.video_voices(task, draft).items():
        mapping[int(number)] = 1 if value == "male" else 2
    lines = [voice_roles.convert_line(line, mapping) for line in draft["lines"]]
    detected = {(r["index"], r["start"], r["end"]): r["speaker"] for r in data.get("rows", [])}
    for line in lines:
        if not line["speaker"]:
            role = detected.get((line.get("index"), line["start"], line["end"]))
            if role:
                line.update(speaker=role, speakers=[role], warnings=[w for w in line["warnings"] if w != voice_roles.UNKNOWN])
        if not line["speaker"]:
            line["confirmed"] = False
    row.draft = {**draft, "mode": voice_roles.MODE, "voices": voice_roles.VOICES.copy(),
                 "speakers": [], "lines": lines, "speakerCount": len({l["speaker"] for l in lines} - {0})}
    row.state, row.message = "review", None
    row.version += 1


def edit(draft, change):
    if change.voices != {1: "male", 2: "female"}:
        raise ReviewError("Hãy tải lại hai giọng đọc của video.")
    original = defaultdict(list)
    edited = defaultdict(list)
    for line in draft["lines"]:
        if is_empty_gap_line(line):
            continue
        original[line["group"]].append(line)
    for line in change.lines:
        edited[line.group].append(line)
    if original.keys() != edited.keys():
        raise ReviewError("Danh sách câu đã thay đổi. Hãy mở lại bản đọc.")
    lines = []
    for group, old in original.items():
        start, end = min(r["start"] for r in old), max(r["end"] for r in old)
        for part in sorted(edited[group], key=lambda r: r.start):
            if part.start != start or not start < part.end <= end:
                raise ReviewError("Mốc tách câu phải nằm trong đoạn thoại và các phần phải nối tiếp nhau.")
            warnings = list(dict.fromkeys(
                warning
                for previous in old
                if previous["start"] < part.end and previous["end"] > part.start
                for warning in voice_roles.sanitize_warnings(previous.get("speaker", 0), previous["warnings"])
                if warning != "Lời đọc vượt thời lượng của câu"
            ))
            dumped = part.model_dump()
            manual_climax = dumped.pop("climax", None)
            item = {**old[0], **dumped, "speakers": [part.speaker] if part.speaker else [],
                    "warnings": warnings, "text": part.text.strip()}
            if manual_climax is not None:
                item["climax"], item["climaxManual"] = bool(manual_climax), True
            if change.generate and ((not item["text"] and not part.confirmed) or part.speaker not in change.voices or
                                    not part.speaker or (item["warnings"] and not part.confirmed)):
                raise ReviewError("Hãy điền lời đọc, chọn giọng và xác nhận các câu cần nghe lại.")
            lines.append(item)
            start = part.end
        if start != end:
            raise ReviewError("Các phần phải bao phủ toàn bộ đoạn thoại.")
    if change.generate and not any(line["text"] for line in lines):
        raise ReviewError("Không có câu thoại nào có nội dung để tạo giọng đọc.")
    return {**draft, "voices": {str(k): v for k, v in change.voices.items()},
            "lines": sorted(lines, key=lambda r: (r["start"], r["end"]))}


def output_path(task, market):
    return speakers.folder(task) / f"{market.id}.mp3"


def export_path(task, market) -> Path | None:
    """Human-readable MP3 path placed next to the video and translated SRT (e.g. data/TT062415/TT062415.KR.mp3)."""
    file_name = (getattr(task, "file_name", None) or "").strip()
    market_code = (getattr(market, "code", None) or "").strip().upper()
    if not file_name or not market_code:
        return None
    try:
        src = speakers.source(task)
    except Exception:
        return None
    return src.with_name(f"{Path(file_name).stem}.{market_code}.mp3")


# Subtitle annotations that describe sound instead of speech: "(Cười)", "[Nhạc]", "（笑）", "【BGM】".
_CAPTION_ANNOTATION_RE = re.compile(r"\([^()]*\)|（[^（）]*）|\[[^\[\]]*\]|［[^［］]*］|【[^【】]*】")
_MUSIC_NOTE_RE = re.compile(r"[♩♪♫♬]")
_WHITESPACE_RE = re.compile(r"\s+")


def _is_speech_char(ch: str) -> bool:
    # Letters and digits, except modifier letters such as the kana prolonged sound mark "ー"
    # (category Lm), which TTS engines cannot voice on their own.
    category = unicodedata.category(ch)
    return (category.startswith("L") and category != "Lm") or category.startswith("N")


def speakable_text(text: str | None) -> str:
    """Return the part of a subtitle line that should be read aloud, or "" when nothing is.

    Sound annotations in brackets and music notes are removed; a line left without any letter or
    digit (e.g. "-", "...", "ー") is not speech. TTS engines return no audio for such lines.
    """
    clean = _CAPTION_ANNOTATION_RE.sub(" ", text or "")
    clean = _WHITESPACE_RE.sub(" ", _MUSIC_NOTE_RE.sub(" ", clean)).strip()
    return clean if any(_is_speech_char(ch) for ch in clean) else ""


def _has_speakable_text(text: str | None) -> bool:
    """Return True if the line has anything to read aloud (see `speakable_text`)."""
    return bool(speakable_text(text))
